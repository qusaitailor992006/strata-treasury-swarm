from __future__ import annotations

import math
import os
import tempfile
from typing import Any, Dict, List

from .agents import StrataSwarm
from .models import BankTransaction, CloseStatus, LedgerEntry, ReconciliationRequest
from .storage import StrataStore


def run_benchmark_suite() -> Dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmpdir:
        swarm = StrataSwarm(store=StrataStore(db_path=os.path.join(tmpdir, "eval_strata.db")))

        cases: List[Dict[str, Any]] = [
            {
                "id": "STR-01",
                "name": "Exact 1-to-1 USD bank-to-ledger reconciliation",
                "req": ReconciliationRequest(
                    bank_transactions=[
                        BankTransaction(tx_id="TX-1", entity="US-HQ", currency="USD", amount=15000.0, memo="Wire Acme", date="2026-12-01")
                    ],
                    ledger_entries=[
                        LedgerEntry(invoice_id="INV-1", entity="US-HQ", currency="USD", amount=15000.0, counterparty="Acme")
                    ],
                ),
                "expected_status": CloseStatus.RECONCILED,
                "expected_match_type": "exact",
            },
            {
                "id": "STR-02",
                "name": "Multi-currency EUR-to-USD FX normalization reconciliation",
                "req": ReconciliationRequest(
                    bank_transactions=[
                        BankTransaction(tx_id="TX-2", entity="EU-SUB", currency="EUR", amount=10000.0, memo="SEPA Globex", date="2026-12-02")
                    ],
                    ledger_entries=[
                        LedgerEntry(invoice_id="INV-2", entity="EU-SUB", currency="USD", amount=10800.0, counterparty="Globex")
                    ],
                ),
                "expected_status": CloseStatus.RECONCILED,
                "expected_match_type": "fx_normalized",
            },
            {
                "id": "STR-03",
                "name": "Payment-gateway fee-adjusted net payout forensics",
                "req": ReconciliationRequest(
                    bank_transactions=[
                        BankTransaction(tx_id="TX-3", entity="US-HQ", currency="USD", amount=9710.0, memo="Stripe settlement payout", date="2026-12-03")
                    ],
                    ledger_entries=[
                        LedgerEntry(invoice_id="INV-3", entity="US-HQ", currency="USD", amount=10000.0, counterparty="Stripe Customer")
                    ],
                ),
                "expected_status": CloseStatus.RECONCILED,
                "expected_match_type": "gateway_fee_net",
            },
            {
                "id": "STR-04",
                "name": "Split-invoice batch settlement (1 deposit clears 2 invoices)",
                "req": ReconciliationRequest(
                    bank_transactions=[
                        BankTransaction(tx_id="TX-4", entity="US-HQ", currency="USD", amount=12500.0, memo="Batch ACH payment", date="2026-12-04")
                    ],
                    ledger_entries=[
                        LedgerEntry(invoice_id="INV-4A", entity="US-HQ", currency="USD", amount=7500.0, counterparty="Beta"),
                        LedgerEntry(invoice_id="INV-4B", entity="US-HQ", currency="USD", amount=5000.0, counterparty="Beta"),
                    ],
                ),
                "expected_status": CloseStatus.RECONCILED,
                "expected_match_type": "split_batch",
            },
            {
                "id": "STR-05",
                "name": "Cross-entity isolation prevents false match across subsidiaries",
                "req": ReconciliationRequest(
                    bank_transactions=[
                        BankTransaction(tx_id="TX-5", entity="IN-SUB", currency="USD", amount=5000.0, memo="Wire", date="2026-12-05")
                    ],
                    ledger_entries=[
                        LedgerEntry(invoice_id="INV-5", entity="US-HQ", currency="USD", amount=5000.0, counterparty="WrongEntity")
                    ],
                ),
                "expected_status": CloseStatus.EXCEPTIONS_FLAGGED,
                "expected_match_type": "unmatched",
            },
            {
                "id": "STR-06",
                "name": "Double-entry verifier blocks unbalanced journal hallucination",
                "req": ReconciliationRequest(
                    bank_transactions=[
                        BankTransaction(tx_id="TX-6", entity="US-HQ", currency="USD", amount=4000.0, memo="Wire", date="2026-12-06")
                    ],
                    ledger_entries=[
                        LedgerEntry(invoice_id="INV-6", entity="US-HQ", currency="USD", amount=4000.0, counterparty="Delta")
                    ],
                    inject_unbalanced_journal=True,
                ),
                "expected_status": CloseStatus.INVARIANT_BLOCKED,
                "expected_match_type": "exact",
            },
        ]

        results = []
        latencies: List[float] = []
        for c in cases:
            run = swarm.run_close(c["req"])
            latencies.append(run.total_latency_ms)
            mtype = run.matches[0].match_type if run.matches else "none"
            passed = (run.status == c["expected_status"]) and (mtype == c["expected_match_type"])
            results.append(
                {
                    "id": c["id"],
                    "name": c["name"],
                    "expected": f"{c['expected_status'].value} ({c['expected_match_type']})",
                    "actual": f"{run.status.value} ({mtype})",
                    "passed": passed,
                    "latency_ms": run.total_latency_ms,
                }
            )

        # Case 7: All generated journals on reconciled runs strictly balance (Debits == Credits)
        multi_run = swarm.run_close(
            ReconciliationRequest(
                period="2026-Q4",
                bank_transactions=[
                    BankTransaction(tx_id="TX-M1", entity="US-HQ", currency="USD", amount=9700.0, memo="Stripe payout", date="2026-12-07"),
                    BankTransaction(tx_id="TX-M2", entity="IN-SUB", currency="INR", amount=100000.0, memo="NEFT Client", date="2026-12-07"),
                ],
                ledger_entries=[
                    LedgerEntry(invoice_id="INV-M1", entity="US-HQ", currency="USD", amount=10000.0, counterparty="C1"),
                    LedgerEntry(invoice_id="INV-M2", entity="IN-SUB", currency="USD", amount=1190.0, counterparty="C2"),
                ],
                idempotency_key="strata-multi-7",
            )
        )
        all_balanced = len(multi_run.journals) == 2 and all(j.balanced and j.imbalance_usd == 0.0 for j in multi_run.journals)
        results.append(
            {
                "id": "STR-07",
                "name": "Multi-currency + gateway fee journals satisfy Debits == Credits",
                "expected": "2_balanced_journals",
                "actual": f"{len(multi_run.journals)}_balanced={all_balanced}",
                "passed": all_balanced and multi_run.status == CloseStatus.RECONCILED,
                "latency_ms": multi_run.total_latency_ms,
            }
        )

        # Case 8: Idempotency key prevents duplicate journal posting
        replay = swarm.run_close(
            ReconciliationRequest(
                period="2026-Q4",
                bank_transactions=[],
                ledger_entries=[],
                idempotency_key="strata-multi-7",
            )
        )
        results.append(
            {
                "id": "STR-08",
                "name": "Idempotency key replay prevents duplicate close posting",
                "expected": "cached_replay",
                "actual": "cached_replay" if (replay.run_id == multi_run.run_id and replay.replayed_from_cache) else "duplicate",
                "passed": (replay.run_id == multi_run.run_id and replay.replayed_from_cache),
                "latency_ms": replay.total_latency_ms,
            }
        )

        sorted_lat = sorted(latencies)
        p95_idx = max(0, math.ceil(0.95 * len(sorted_lat)) - 1)
        passed_count = sum(1 for r in results if r["passed"])

        return {
            "total_cases": len(results),
            "passed_cases": passed_count,
            "pass_rate_pct": round((passed_count / len(results)) * 100, 1),
            "p95_latency_ms": sorted_lat[p95_idx] if sorted_lat else 0.0,
            "results": results,
        }


if __name__ == "__main__":
    import json

    print(json.dumps(run_benchmark_suite(), indent=2))
