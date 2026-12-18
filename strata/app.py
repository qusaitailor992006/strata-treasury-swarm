from __future__ import annotations

import os
from typing import List

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .agents import StrataSwarm
from .evals import run_benchmark_suite
from .models import ReconciliationRequest, ReconciliationRun

app = FastAPI(
    title="STRATA — Autonomous Multi-Entity Reconciliation & Treasury Close Swarm",
    version="1.0.0",
)

swarm = StrataSwarm()
STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
if os.path.isdir(STATIC_DIR):
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
def dashboard() -> FileResponse:
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "service": "strata-treasury-swarm"}


@app.post("/api/reconcile", response_model=ReconciliationRun)
def run_reconciliation(req: ReconciliationRequest) -> ReconciliationRun:
    return swarm.run_close(req)


@app.get("/api/reconcile/runs", response_model=List[ReconciliationRun])
def list_runs(limit: int = 20) -> List[ReconciliationRun]:
    return swarm.store.list_runs(limit=limit)


@app.post("/api/evals/run")
def run_evals() -> dict:
    return run_benchmark_suite()
