"""Real-Time Financial Signal & Compliance Screener package."""

from financial_signal_screener.db import (
    DEFAULT_DB_PATH,
    get_audit_logs,
    init_db,
    load_company_memory,
    log_signal_audit,
    save_company_decision,
)
from financial_signal_screener.dispatcher import (
    dispatch_result,
    dispatch_webhook,
    render_decision_card,
)
from financial_signal_screener.models import (
    CompanyMemoryContext,
    MarketSignal,
    MarketSignalClassification,
    MarketSignalComparison,
    MarketSignalDecision,
    MarketSignalFacts,
    SignalWorkflowResult,
    StructuredModel,
    TelemetryMetrics,
)
from financial_signal_screener.pipeline import run_signal_pipeline
from financial_signal_screener.router import classify_market_signal

__version__ = "0.2.0"

__all__ = [
    "DEFAULT_DB_PATH",
    "CompanyMemoryContext",
    "MarketSignal",
    "MarketSignalClassification",
    "MarketSignalComparison",
    "MarketSignalDecision",
    "MarketSignalFacts",
    "SignalWorkflowResult",
    "StructuredModel",
    "TelemetryMetrics",
    "__version__",
    "classify_market_signal",
    "dispatch_result",
    "dispatch_webhook",
    "get_audit_logs",
    "init_db",
    "load_company_memory",
    "log_signal_audit",
    "render_decision_card",
    "run_signal_pipeline",
    "save_company_decision",
]
