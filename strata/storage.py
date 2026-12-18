from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from typing import Iterator, List, Optional

from .models import ReconciliationRun


DEFAULT_DB_PATH = os.environ.get(
    "STRATA_DB_PATH",
    os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "strata.db"),
)


class StrataStore:
    """SQLite WAL storage for multi-entity close runs and verified double-entry journals."""

    def __init__(self, db_path: str = DEFAULT_DB_PATH) -> None:
        self.db_path = db_path
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        self._init_db()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS reconciliation_runs (
                    run_id TEXT PRIMARY KEY,
                    idempotency_key TEXT UNIQUE,
                    status TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS posted_journals (
                    journal_id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    total_usd REAL NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    def get_by_idempotency(self, key: str) -> Optional[ReconciliationRun]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM reconciliation_runs WHERE idempotency_key = ?", (key,)
            ).fetchone()
            return ReconciliationRun.model_validate_json(row["payload_json"]) if row else None

    def save_run(self, run: ReconciliationRun) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO reconciliation_runs (run_id, idempotency_key, status, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    status = excluded.status,
                    payload_json = excluded.payload_json
                """,
                (run.run_id, run.idempotency_key, run.status.value, run.model_dump_json(), run.created_at),
            )

    def list_runs(self, limit: int = 20) -> List[ReconciliationRun]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT payload_json FROM reconciliation_runs ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
            return [ReconciliationRun.model_validate_json(r["payload_json"]) for r in rows]

    def post_journal(self, journal_id: str, run_id: str, total_usd: float, created_at: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO posted_journals (journal_id, run_id, total_usd, created_at) VALUES (?, ?, ?, ?)",
                (journal_id, run_id, total_usd, created_at),
            )
