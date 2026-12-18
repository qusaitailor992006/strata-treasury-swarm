from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class CloseStatus(str, Enum):
    RECONCILED = "reconciled"
    EXCEPTIONS_FLAGGED = "exceptions_flagged"
    INVARIANT_BLOCKED = "invariant_blocked"


class BankTransaction(BaseModel):
    tx_id: str
    entity: str
    currency: str = "USD"
    amount: float
    memo: str
    date: str


class LedgerEntry(BaseModel):
    invoice_id: str
    entity: str
    currency: str = "USD"
    amount: float
    counterparty: str


class JournalLine(BaseModel):
    account: str
    debit_usd: float = 0.0
    credit_usd: float = 0.0


class ProposedJournal(BaseModel):
    journal_id: str
    description: str
    lines: List[JournalLine]
    balanced: bool = False
    imbalance_usd: float = 0.0


class MatchResult(BaseModel):
    tx_id: str
    matched_invoices: List[str]
    match_type: str  # exact | fx_normalized | split_batch | gateway_fee_net | unmatched
    bank_usd: float
    ledger_usd: float
    fee_variance_usd: float = 0.0
    confidence: float


class ReconciliationRequest(BaseModel):
    period: str = "2026-12"
    bank_transactions: List[BankTransaction]
    ledger_entries: List[LedgerEntry]
    idempotency_key: Optional[str] = None
    inject_unbalanced_journal: bool = False


class ReconciliationRun(BaseModel):
    run_id: str
    idempotency_key: Optional[str] = None
    period: str
    status: CloseStatus
    replayed_from_cache: bool = False
    matches: List[MatchResult] = Field(default_factory=list)
    unmatched_tx_ids: List[str] = Field(default_factory=list)
    journals: List[ProposedJournal] = Field(default_factory=list)
    invariant_errors: List[str] = Field(default_factory=list)
    total_reconciled_usd: float = 0.0
    auto_match_rate_pct: float = 0.0
    total_latency_ms: float = 0.0
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
