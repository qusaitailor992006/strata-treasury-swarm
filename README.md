# STRATA — Autonomous Multi-Entity Treasury & Reconciliation Close Swarm

[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-09090b?style=flat&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Microservice-09090b?style=flat&logo=fastapi&logoColor=38bdf8)](https://fastapi.tiangolo.com/)
[![Evals](https://img.shields.io/badge/Eval_Pass_Rate-8%2F8_(100%25)-10b981?style=flat)](#verified-benchmark-results)
[![Invariant](https://img.shields.io/badge/Accounting_Invariant-Debits_%3D%3D_Credits-38bdf8?style=flat)](#how-it-works-under-the-hood)

> **A 3-agent autonomous financial close swarm that normalizes multi-currency (`USD`, `EUR`, `GBP`, `INR`) bank feeds, resolves split-invoice batch deposits and payment-gateway fee deductions, and rejects unbalanced journal entries via deterministic double-entry invariant verification (`Debits == Credits`).**

**Live Portfolio:** [`qusaitailor992006.github.io/qusai-portfolio`](https://qusaitailor992006.github.io/qusai-portfolio/) · **Author:** Qusai Mustafa Tailor ([LinkedIn](https://www.linkedin.com/in/qusai-tailor))

---

## Why Accounting Automation Needs Deterministic Invariants

Using LLMs alone for treasury reconciliation and month-end close fails in enterprise finance for two reasons:
1. **Real Bank Feeds Are Messy:** Customers settle 2–3 open invoices in a single ACH batch, pay in `EUR` or `INR` against `USD` ledgers, or trigger payment-gateway net settlements (e.g., Stripe/Razorpay deducting 1%–4.5% fees).
2. **Zero Tolerance for Hallucinated Journals:** A single unbalanced journal entry corrupts the general ledger. Probabilistic reasoning must never bypass `Debits == Credits`.

**STRATA** pairs algorithmic matching forensics with an unbreakable accounting invariant gate.

---

## System Architecture

```mermaid
flowchart LR
    In["BankTransactions + LedgerEntries + idempotency_key"] --> API["FastAPI Close API"]
    API --> A1["1. IngestionNormalizationAgent (USD / EUR / GBP / INR -> Base USD)"]
    A1 --> A2["2. ForensicsMatchingAgent (Entity-Isolated Matching Engine)"]
    A2 --> M1["Exact / FX Match (±$0.05)"]
    A2 --> M2["Gateway Fee Net Match (1%–4.5% fee memo forensics)"]
    A2 --> M3["Split-Invoice Batch Match (2–3 open invoices)"]
    M1 & M2 & M3 --> A3["3. DoubleEntryVerifierAgent (Debits == Credits Invariant)"]
    A3 -- Balanced --> Post["Commit Verified Journals to SQLite WAL (RECONCILED)"]
    A3 -- Imbalance Detected --> Block["CloseStatus.INVARIANT_BLOCKED (Zero Posting)"]
```

---

## How It Works Under the Hood

### 1. `IngestionNormalizationAgent` (`strata/agents.py`)
- Normalizes multi-currency bank transactions and open ledger invoices into base USD (`USD`, `EUR`, `GBP`, `INR`) before matching.
- Enforces **strict subsidiary isolation** (`entry.entity == tx.entity`) so an identical dollar amount in `US-HQ` can never falsely clear an invoice in `IN-SUB`.

### 2. `ForensicsMatchingAgent` (3-Tier Resolution Cascade)
For each bank deposit within an entity's open ledger pool:
1. **Exact & FX-Normalized 1-to-1 Match (`exact` / `fx_normalized`):** Matches within `$0.05` rounding tolerance (`0.99` confidence).
2. **Gateway-Fee Net Payout Forensics (`gateway_fee_net`):** Detects processor keywords (`stripe`, `razorpay`, `payout`, `settlement`, `fee`) in bank memos and matches net deposits where `0 < (ledger_usd - bank_usd) <= max($5.00, 4.5% of invoice)`, automatically allocating the difference to `6210-Payment-Gateway-Fees` (`0.95` confidence).
3. **Split-Invoice Batch Clearing (`split_batch`):** Uses combinatorial subset matching over 2- and 3-invoice combinations to clear lump-sum ACH/wire batch payments (`0.97` confidence).
- Unresolved deposits are surfaced cleanly in `unmatched_tx_ids` (`CloseStatus.EXCEPTIONS_FLAGGED`).

### 3. `DoubleEntryVerifierAgent` (Zero-Hallucination Gate)
- Constructs structured `ProposedJournal` entries across `1010-Cash-Operating-USD`, `6210-Payment-Gateway-Fees` (when applicable), and `1200-Accounts-Receivable`.
- Verifies `abs(sum(debits) - sum(credits)) < 0.01` and `len(lines) >= 2`.
- If any imbalance is detected (verified via `inject_unbalanced_journal=True` fault injection), the entire close transitions to `CloseStatus.INVARIANT_BLOCKED` and **zero journals are posted** to `posted_journals` in SQLite WAL (`strata/storage.py`).

---

## Verified Benchmark Results

Running `python -m strata.evals` executes 8 multi-entity treasury close scenarios in an isolated SQLite WAL database:

| Metric | Measured Result |
| :--- | :--- |
| **Unit & FastAPI Integration Tests (`tests/test_strata.py`)** | **4 / 4 passed** (`0.382s`) |
| **Treasury Close Eval Suite (`strata/evals.py`)** | **8 / 8 passed (100.0%)** |
| **Double-Entry Invariant Enforcement** | **100%** unbalanced entries blocked |
| **P95 Close Latency** | **6.757 ms** |

<details>
<summary>Inspect all 8 verified evaluation cases</summary>

- `STR-01`: Exact 1-to-1 USD bank-to-ledger reconciliation → `reconciled (exact)` (`5.686 ms`)
- `STR-02`: Multi-currency EUR-to-USD FX normalization → `reconciled (fx_normalized)` (`4.923 ms`)
- `STR-03`: Payment-gateway fee-adjusted net payout forensics → `reconciled (gateway_fee_net)` (`5.065 ms`)
- `STR-04`: Split-invoice batch settlement (1 deposit clears 2 invoices) → `reconciled (split_batch)` (`6.757 ms`)
- `STR-05`: Cross-entity isolation prevents false match across subsidiaries → `exceptions_flagged (unmatched)` (`0.085 ms`)
- `STR-06`: Double-entry verifier blocks unbalanced journal hallucination → `invariant_blocked` (`0.148 ms`)
- `STR-07`: Multi-currency + gateway fee journals strictly satisfy `Debits == Credits` (`13.804 ms`)
- `STR-08`: Idempotency key replay prevents duplicate close posting (`cached_replay`, `13.804 ms`)

</details>

---

## Project Structure

```text
strata-treasury-swarm/
├── strata/
│   ├── app.py              # FastAPI reconciliation API & close dashboard server
│   ├── agents.py           # IngestionNormalization, ForensicsMatching, DoubleEntryVerifier, StrataSwarm
│   ├── evals.py            # 8-case reproducible treasury & accounting invariant benchmark
│   ├── models.py           # Pydantic v2 transaction, journal & close schemas
│   ├── storage.py          # SQLite WAL persistence (reconciliation_runs, posted_journals)
│   └── static/index.html   # Interactive Treasury Close & Journal Verifier UI
├── tests/
│   └── test_strata.py      # Unit + FastAPI TestClient integration suite (4 tests)
├── Dockerfile
└── requirements.txt
```

---

## Quickstart & Verification

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Run automated unit & API integration tests
python -m unittest discover -s tests -v

# 3. Run the 8-case close evaluation suite
python -m strata.evals

# 4. Launch the Treasury Close Dashboard & API
uvicorn strata.app:app --reload --port 8002
```

Open **`http://localhost:8002`** for the interactive UI or **`http://localhost:8002/docs`** for OpenAPI Swagger docs.
