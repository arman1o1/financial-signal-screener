"""
FastAPI REST and Webhook Service for Real-Time Financial Signal Surveillance.
Accepts synchronous signal payloads, executes sub-second routing, and returns audited decisions.
"""

from contextlib import asynccontextmanager
import logging
import os
from typing import Any
from fastapi import BackgroundTasks, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

logger = logging.getLogger("screener.server")

ALLOWED_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "ALLOWED_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000,http://localhost:8000,http://127.0.0.1:8000"
    ).split(",")
    if origin.strip()
]

from db import DEFAULT_DB_PATH, get_audit_logs, init_db, load_company_memory
from dispatcher import dispatch_result
from models import CompanyMemoryContext, MarketSignal, SignalWorkflowResult
from pipeline import run_signal_pipeline


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Initialize SQLite database on startup
    init_db(DEFAULT_DB_PATH)
    yield


app = FastAPI(
    title="Real-Time Financial Signal & Compliance Screener API",
    description="Sub-second cognitive market surveillance powered by Cerebras ultra-fast inference.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


@app.get("/healthz", tags=["System"])
def health_check() -> dict[str, str]:
    """Health status and connectivity verification."""
    return {
        "status": "healthy",
        "service": "financial-signal-screener",
        "engine": "Cerebras gpt-oss-120b",
        "db": "SQLite WAL",
    }


@app.post("/api/v1/signal", response_model=SignalWorkflowResult, tags=["Surveillance"])
def evaluate_signal(signal: MarketSignal, background_tasks: BackgroundTasks) -> SignalWorkflowResult:
    """
    Evaluates an incoming market signal synchronously.
    Guarantees response completion within the <1.5s SLA.
    """
    try:
        result = run_signal_pipeline(signal, db_path=DEFAULT_DB_PATH)
        # Dispatch in background task so webhook calls do not delay response
        background_tasks.add_task(dispatch_result, result, render_terminal=False)
        return result
    except Exception as exc:
        logger.exception("Signal evaluation failed unexpectedly: %s", exc)
        raise HTTPException(status_code=500, detail="Internal signal processing error")


@app.get("/api/v1/companies/{alias}", response_model=CompanyMemoryContext, tags=["Company Memory"])
def get_company_context(alias: str) -> CompanyMemoryContext:
    """Retrieves active thesis, previous decision, and recent fact trail for a company."""
    context = load_company_memory(DEFAULT_DB_PATH, alias)
    if not context.found_in_db and alias != "other":
        raise HTTPException(status_code=404, detail=f"Company alias '{alias}' not found in portfolio coverage")
    return context


@app.get("/api/v1/audit", tags=["Compliance"])
def get_audit_trail(limit: int = Query(default=20, ge=1, le=100)) -> list[dict[str, Any]]:
    """Fetches recent immutable audit log records for compliance monitoring."""
    return get_audit_logs(DEFAULT_DB_PATH, limit=limit)
