from __future__ import annotations

import os
import tempfile
import unittest

from fastapi.testclient import TestClient

from strata.agents import StrataSwarm
from strata.app import app
from strata.evals import run_benchmark_suite
from strata.models import BankTransaction, CloseStatus, LedgerEntry, ReconciliationRequest
from strata.storage import StrataStore


class TestStrataSwarm(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.swarm = StrataSwarm(store=StrataStore(db_path=os.path.join(self.tmpdir.name, "s.db")))

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_split_batch_and_fx_reconciliation(self) -> None:
        run = self.swarm.run_close(
            ReconciliationRequest(
                bank_transactions=[
                    BankTransaction(tx_id="T1", entity="US", currency="USD", amount=1500.0, memo="Batch ACH", date="2026-12-01"),
                    BankTransaction(tx_id="T2", entity="EU", currency="EUR", amount=1000.0, memo="Wire", date="2026-12-01"),
                ],
                ledger_entries=[
                    LedgerEntry(invoice_id="I1", entity="US", currency="USD", amount=1000.0, counterparty="A"),
                    LedgerEntry(invoice_id="I2", entity="US", currency="USD", amount=500.0, counterparty="A"),
                    LedgerEntry(invoice_id="I3", entity="EU", currency="USD", amount=1080.0, counterparty="B"),
                ],
            )
        )
        self.assertEqual(run.status, CloseStatus.RECONCILED)
        self.assertEqual(run.auto_match_rate_pct, 100.0)
        self.assertTrue(all(j.balanced for j in run.journals))

    def test_unbalanced_journal_is_blocked_by_invariant_verifier(self) -> None:
        run = self.swarm.run_close(
            ReconciliationRequest(
                bank_transactions=[
                    BankTransaction(tx_id="T1", entity="US", currency="USD", amount=1000.0, memo="Wire", date="2026-12-01")
                ],
                ledger_entries=[
                    LedgerEntry(invoice_id="I1", entity="US", currency="USD", amount=1000.0, counterparty="A")
                ],
                inject_unbalanced_journal=True,
            )
        )
        self.assertEqual(run.status, CloseStatus.INVARIANT_BLOCKED)
        self.assertEqual(len(run.invariant_errors), 1)

    def test_evals_pass_100_percent(self) -> None:
        report = run_benchmark_suite()
        self.assertEqual(report["total_cases"], 8)
        self.assertEqual(report["passed_cases"], 8)

    def test_fastapi_endpoints(self) -> None:
        client = TestClient(app)
        self.assertEqual(client.get("/health").status_code, 200)
        self.assertEqual(client.get("/").status_code, 200)
        ev = client.post("/api/evals/run")
        self.assertEqual(ev.status_code, 200)
        self.assertEqual(ev.json()["pass_rate_pct"], 100.0)


if __name__ == "__main__":
    unittest.main()
