"""Sub-100ms cognitive triage router for incoming market signals.

Classifies signal relevance, maps entity to tracked alias, and assigns
one of four execution paths: ``ignore``, ``quick_update``, ``fact_refresh``, ``full_review``.
"""

from __future__ import annotations

from typing import Any

from financial_signal_screener.client import call_structured_cerebras
from financial_signal_screener.models import (
    MarketSignal,
    MarketSignalClassification,
    TelemetryMetrics,
)

ROUTER_SYSTEM_PROMPT = """
You are an institutional financial signal router for an equity research coverage universe.
Your task is to evaluate incoming signals, map them to a tracked company alias, and select the optimal execution path.

Tracked company aliases:
- 'chipmaker': AI accelerators, GPUs, semiconductor packaging, datacenter compute, fabs.
- 'automotive_company': Electric vehicles, autonomous driving software, battery materials, auto tariffs.
- 'media_company': Streaming services, linear television advertising, theatrical box office, sports broadcasting rights.
- 'other': Any untracked company, general macro gossip, or unrelated news.

Execution Paths:
- 'ignore': Irrelevant noise, sports/celebrity news, or entity is 'other'. No downstream tools execute.
- 'quick_update': Highly relevant confirmatory news reinforcing the existing investment thesis.
- 'fact_refresh': Relevant news presenting incremental operational facts without challenging thesis.
- 'full_review': Critical adverse event (regulatory probe, safety recall, margin collapse, supplier dispute) that may overturn the prior stance.

Be aggressive with pruning: noise must route to 'ignore' immediately.
"""

ROUTER_USER_PROMPT = """
Incoming Signal:
Title: {title}
Source: {source}
Timestamp: {timestamp}
Content: {content}

Output a strict MarketSignalClassification.
"""


def classify_market_signal(
    signal: MarketSignal,
    client: Any = None,
    max_tokens: int = 180,
) -> tuple[MarketSignalClassification, TelemetryMetrics]:
    """Classifies a market signal and selects the cognitive execution path."""
    user_prompt = ROUTER_USER_PROMPT.format(
        title=signal.title,
        source=signal.source,
        timestamp=signal.timestamp,
        content=signal.content or "No extended content provided.",
    )

    classification, raw_metrics = call_structured_cerebras(
        schema_model=MarketSignalClassification,
        user_prompt=user_prompt,
        system_prompt=ROUTER_SYSTEM_PROMPT,
        client=client,
        max_completion_tokens=max_tokens,
        temperature=0.0,
    )

    telemetry = TelemetryMetrics(
        total_duration_ms=float(raw_metrics["total_time_ms"]),
        classification_ms=float(raw_metrics["total_time_ms"]),
        tokens_per_second=float(raw_metrics["tokens_per_second"]),
        completion_tokens=int(raw_metrics["completion_tokens"]),
        latency_ms=float(raw_metrics["latency_ms"]),
        provider=str(raw_metrics["provider"]),
    )

    return classification, telemetry
