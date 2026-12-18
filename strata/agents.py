from __future__ import annotations

import itertools
import time
import uuid
from typing import Dict, List, Optional, Tuple

from .models import (
    BankTransaction,
    CloseStatus,
    JournalLine,
    LedgerEntry,
    MatchResult,
    ProposedJournal,
    ReconciliationRequest,
    ReconciliationRun,
)
from .storage import StrataStore


FX_TO_USD = {
    "USD": 1.0,
    "EUR": 1.08,
    "GBP": 1.27,
    "INR": 0.0119,
}


class IngestionNormalizationAgent:
    """Normalizes multi-currency bank and ledger amounts into base USD."""

    @staticmethod
    def to_usd(amount: float, currency: str) -> float:
        rate = FX_TO_USD.get(currency.upper(), 1.0)
        return round(amount * rate, 2)


class ForensicsMatchingAgent:
    """Resolves exact, FX-normalized, gateway-fee net, and split-invoice batch matches."""

    def match(
        self, bank_txs: List[BankTransaction], ledger_entries: List[LedgerEntry]
    ) -> Tuple[List[MatchResult], List[str]]:
        available = {
            e.invoice_id: {
                "entry": e,
                "usd": IngestionNormalizationAgent.to_usd(e.amount, e.currency),
            }
            for e in ledger_entries
        }
        results: List[MatchResult] = []
        unmatched: List[str] = []

        for tx in bank_txs:
            bank_usd = IngestionNormalizationAgent.to_usd(tx.amount, tx.currency)
            entity_pool = [
                (inv_id, info) for inv_id, info in available.items() if info["entry"].entity == tx.entity
            ]

            # 1. Exact / FX-normalized 1-to-1 match (within $0.05 rounding)
            exact_hit = None
            for inv_id, info in entity_pool:
                if abs(info["usd"] - bank_usd) <= 0.05:
                    exact_hit = (inv_id, info)
                    break

            if exact_hit:
                inv_id, info = exact_hit
                match_type = "fx_normalized" if tx.currency.upper() != info["entry"].currency.upper() else "exact"
                results.append(
                    MatchResult(
                        tx_id=tx.tx_id,
                        matched_invoices=[inv_id],
                        match_type=match_type,
                        bank_usd=bank_usd,
                        ledger_usd=info["usd"],
                        fee_variance_usd=round(info["usd"] - bank_usd, 2),
                        confidence=0.99,
                    )
                )
                del available[inv_id]
                continue

            # 2. Payment-gateway fee-adjusted match (e.g., Stripe/Razorpay 1%-4% fee deduction)
            memo_low = tx.memo.lower()
            is_gateway = any(k in memo_low for k in ["stripe", "razorpay", "payout", "settlement", "fee"])
            fee_hit = None
            if is_gateway:
                for inv_id, info in entity_pool:
                    diff = info["usd"] - bank_usd
                    if 0 < diff <= max(5.0, info["usd"] * 0.045):
                        fee_hit = (inv_id, info)
                        break

            if fee_hit:
                inv_id, info = fee_hit
                results.append(
                    MatchResult(
                        tx_id=tx.tx_id,
                        matched_invoices=[inv_id],
                        match_type="gateway_fee_net",
                        bank_usd=bank_usd,
                        ledger_usd=info["usd"],
                        fee_variance_usd=round(info["usd"] - bank_usd, 2),
                        confidence=0.95,
                    )
                )
                del available[inv_id]
                continue

            # 3. Split-invoice batch settlement (1 deposit paying 2 or 3 open invoices)
            batch_hit: Optional[List[Tuple[str, dict]]] = None
            for r in (2, 3):
                for combo in itertools.combinations(entity_pool, r):
                    combo_sum = round(sum(item[1]["usd"] for item in combo), 2)
                    if abs(combo_sum - bank_usd) <= 0.05:
                        batch_hit = list(combo)
                        break
                if batch_hit:
                    break

            if batch_hit:
                inv_ids = [item[0] for item in batch_hit]
                ledger_sum = round(sum(item[1]["usd"] for item in batch_hit), 2)
                results.append(
                    MatchResult(
                        tx_id=tx.tx_id,
                        matched_invoices=inv_ids,
                        match_type="split_batch",
                        bank_usd=bank_usd,
                        ledger_usd=ledger_sum,
                        fee_variance_usd=round(ledger_sum - bank_usd, 2),
                        confidence=0.97,
                    )
                )
                for inv_id in inv_ids:
                    del available[inv_id]
                continue

            unmatched.append(tx.tx_id)
            results.append(
                MatchResult(
                    tx_id=tx.tx_id,
                    matched_invoices=[],
                    match_type="unmatched",
                    bank_usd=bank_usd,
                    ledger_usd=0.0,
                    confidence=0.0,
                )
            )

        return results, unmatched


class DoubleEntryVerifierAgent:
    """Enforces Debits == Credits invariant before allowing any journal entry to post."""

    @staticmethod
    def build_and_verify(matches: List[MatchResult], inject_unbalanced: bool = False) -> Tuple[List[ProposedJournal], List[str]]:
        journals: List[ProposedJournal] = []
        errors: List[str] = []

        for m in matches:
            if m.match_type == "unmatched":
                continue

            lines = [
                JournalLine(account="1010-Cash-Operating-USD", debit_usd=m.bank_usd, credit_usd=0.0),
            ]
            if m.fee_variance_usd > 0.01:
                lines.append(
                    JournalLine(account="6210-Payment-Gateway-Fees", debit_usd=m.fee_variance_usd, credit_usd=0.0)
                )
            credit_amount = m.ledger_usd if not inject_unbalanced else round(m.ledger_usd + 100.0, 2)
            lines.append(
                JournalLine(account="1200-Accounts-Receivable", debit_usd=0.0, credit_usd=credit_amount)
            )

            total_debits = round(sum(l.debit_usd for l in lines), 2)
            total_credits = round(sum(l.credit_usd for l in lines), 2)
            imbalance = round(abs(total_debits - total_credits), 2)
            balanced = imbalance < 0.01 and len(lines) >= 2

            jid = f"JRN-{uuid.uuid4().hex[:8].upper()}"
            if not balanced:
                errors.append(
                    f"Double-entry invariant violation on {jid} ({m.tx_id}): "
                    f"Debits=${total_debits:.2f} != Credits=${total_credits:.2f}"
                )

            journals.append(
                ProposedJournal(
                    journal_id=jid,
                    description=f"Clear {', '.join(m.matched_invoices)} ({m.match_type})",
                    lines=lines,
                    balanced=balanced,
                    imbalance_usd=imbalance,
                )
            )

        return journals, errors


class StrataSwarm:
    """Coordinates Ingestion -> Forensics Matching -> Double-Entry Invariant Verifier."""

    def __init__(self, store: Optional[StrataStore] = None) -> None:
        self.store = store or StrataStore()
        self.matcher = ForensicsMatchingAgent()
        self.verifier = DoubleEntryVerifierAgent()

    def run_close(self, req: ReconciliationRequest) -> ReconciliationRun:
        if req.idempotency_key:
            cached = self.store.get_by_idempotency(req.idempotency_key)
            if cached:
                cached.replayed_from_cache = True
                return cached

        t0 = time.perf_counter()
        run_id = f"close_{uuid.uuid4().hex[:10]}"

        matches, unmatched = self.matcher.match(req.bank_transactions, req.ledger_entries)
        journals, invariant_errors = self.verifier.build_and_verify(
            matches, inject_unbalanced=req.inject_unbalanced_journal
        )

        if invariant_errors:
            status = CloseStatus.INVARIANT_BLOCKED
        elif unmatched:
            status = CloseStatus.EXCEPTIONS_FLAGGED
        else:
            status = CloseStatus.RECONCILED

        if not invariant_errors:
            for j in journals:
                total_debit = round(sum(l.debit_usd for l in j.lines), 2)
                self.store.post_journal(j.journal_id, run_id, total_debit, req.period)

        total_reconciled = round(sum(m.ledger_usd for m in matches if m.match_type != "unmatched"), 2)
        total_tx = max(1, len(req.bank_transactions))
        matched_count = len([m for m in matches if m.match_type != "unmatched"])

        run = ReconciliationRun(
            run_id=run_id,
            idempotency_key=req.idempotency_key,
            period=req.period,
            status=status,
            matches=matches,
            unmatched_tx_ids=unmatched,
            journals=journals,
            invariant_errors=invariant_errors,
            total_reconciled_usd=total_reconciled,
            auto_match_rate_pct=round((matched_count / total_tx) * 100, 1),
            total_latency_ms=round((time.perf_counter() - t0) * 1000, 3),
        )
        self.store.save_run(run)
        return run
