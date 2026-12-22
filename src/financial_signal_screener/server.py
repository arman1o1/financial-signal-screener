"""FastAPI REST and Webhook Service for Real-Time Financial Signal Surveillance.

Accepts synchronous signal payloads, executes sub-second routing, and returns audited decisions.
"""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from financial_signal_screener import __version__
from financial_signal_screener.client import get_cerebras_client, get_default_model
from financial_signal_screener.db import (
    DEFAULT_DB_PATH,
    get_audit_logs,
    init_db,
    load_company_memory,
)
from financial_signal_screener.dispatcher import dispatch_result
from financial_signal_screener.models import (
    CompanyMemoryContext,
    MarketSignal,
    SignalWorkflowResult,
)
from financial_signal_screener.pipeline import run_signal_pipeline

logger = logging.getLogger("financial_signal_screener.server")

DEFAULT_ALLOWED_ORIGINS = (
    "http://localhost:3000,http://127.0.0.1:3000,http://localhost:8000,http://127.0.0.1:8000"
)


def _load_allowed_origins() -> list[str]:
    raw = os.getenv("ALLOWED_ORIGINS", DEFAULT_ALLOWED_ORIGINS)
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


def create_app(db_path: Path | str | None = None) -> FastAPI:
    """Creates a configured FastAPI application bound to ``db_path``."""
    resolved_db_path = Path(db_path) if db_path is not None else DEFAULT_DB_PATH

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        init_db(application.state.db_path)
        cerebras_client = get_cerebras_client()
        application.state.cerebras_client = cerebras_client
        try:
            yield
        finally:
            close_fn = getattr(cerebras_client, "close", None)
            if callable(close_fn):
                close_fn()

    application = FastAPI(
        title="Real-Time Financial Signal & Compliance Screener API",
        description="Sub-second cognitive market surveillance powered by Cerebras ultra-fast inference.",
        version=__version__,
        lifespan=lifespan,
    )
    application.state.db_path = resolved_db_path
    application.state.cerebras_client = None

    allowed_origins = _load_allowed_origins()
    application.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials="*" not in allowed_origins,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

    @application.get("/healthz", tags=["System"])
    def health_check() -> dict[str, str]:
        """Health status and connectivity verification."""
        return {
            "status": "healthy",
            "service": "financial-signal-screener",
            "engine": f"Cerebras {get_default_model()}",
            "db": "SQLite WAL",
        }

    @application.post(
        "/api/v1/signal",
        response_model=SignalWorkflowResult,
        tags=["Surveillance"],
    )
    def evaluate_signal(
        signal: MarketSignal,
        background_tasks: BackgroundTasks,
    ) -> SignalWorkflowResult:
        """Evaluates an incoming market signal synchronously within the <1.5s SLA."""
        try:
            result = run_signal_pipeline(
                signal,
                db_path=application.state.db_path,
                client=application.state.cerebras_client,
            )
            background_tasks.add_task(dispatch_result, result, render_terminal=False)
            return result
        except Exception as exc:
            logger.exception("Signal evaluation failed unexpectedly")
            raise HTTPException(
                status_code=500,
                detail="Internal signal processing error",
            ) from exc

    @application.get(
        "/api/v1/companies/{alias}",
        response_model=CompanyMemoryContext,
        tags=["Company Memory"],
    )
    def get_company_context(alias: str) -> CompanyMemoryContext:
        """Retrieves active thesis, previous decision, and recent fact trail for a company."""
        context = load_company_memory(application.state.db_path, alias)
        if not context.found_in_db and alias != "other":
            raise HTTPException(
                status_code=404,
                detail=f"Company alias '{alias}' not found in portfolio coverage",
            )
        return context

    @application.get("/api/v1/audit", tags=["Compliance"])
    def get_audit_trail(
        limit: int = Query(default=20, ge=1, le=100),
    ) -> list[dict[str, Any]]:
        """Fetches recent immutable audit log records for compliance monitoring."""
        return get_audit_logs(application.state.db_path, limit=limit)

    return application


app = create_app()
