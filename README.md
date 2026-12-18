# STRATA — Autonomous Multi-Entity Reconciliation & Treasury Close Swarm

3-agent autonomous close swarm (`IngestionNormalizationAgent` -> `ForensicsMatchingAgent` -> `DoubleEntryVerifierAgent`) handling multi-currency FX conversion, gateway-fee net payouts, split-invoice batch reconciliation, and deterministic `Debits == Credits` double-entry invariant verification.

```bash
pip install -r requirements.txt
uvicorn strata.app:app --reload --port 8002
python -m unittest discover -s tests -v
python -m strata.evals
```
