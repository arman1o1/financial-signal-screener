"""Synchronous, sub-second cognitive pipeline orchestrating:

Signal Triage -> Company Memory Retrieval -> Fact Extraction -> Thesis Delta Comparison -> Decision Synthesis.
"""

from __future__ import annotations

import hashlib
import time
from pathlib import Path
from typing import Any

from financial_signal_screener.client import call_structured_cerebras, get_cerebras_client
from financial_signal_screener.db import (
    DEFAULT_DB_PATH,
    db_connection,
    init_db,
    load_company_memory,
    log_signal_audit,
    save_company_decision,
)
from financial_signal_screener.models import (
    MarketSignal,
    MarketSignalComparison,
    MarketSignalDecision,
    MarketSignalFacts,
    SignalWorkflowResult,
    TelemetryMetrics,
)
from financial_signal_screener.router import classify_market_signal

FACTS_SYSTEM_PROMPT = """
You are an equity research fact extractor.
Analyze the provided market signal for the specified company.
Extract only verified facts and concrete metric changes (revenue %, cost shifts, lead times, regulatory actions).
Classify signal sentiment as positive, neutral, negative, or mixed.
"""

COMPARISON_SYSTEM_PROMPT = """
You are a portfolio risk officer.
Compare the newly extracted facts against the prior company memory and historical analyst decision.
Identify any contradictions, unexpected divergences, or confirmations.
Determine if the prior stance is consistent, weakened, or contradicted.
"""

DECISION_SYSTEM_PROMPT = """
You are the Chief Investment Officer.
Synthesize the signal, historical company context, fresh facts, and delta comparison.
Issue an updated, actionable investment recommendation (buy, sell, watch, or ignore) with risk rating and time horizon.
Keep summary concise, authoritative, and direct.
"""


def _generate_signal_id(signal: MarketSignal) -> str:
    """Generates a deterministic 10-char signal identifier."""
    raw = f"{signal.title}_{signal.timestamp}_{signal.source}"
    return f"sig_{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:10]}"


def run_signal_pipeline(
    signal: MarketSignal,
    db_path: Path | str = DEFAULT_DB_PATH,
    client: Any = None,
    save_to_db: bool = True,
) -> SignalWorkflowResult:
    """Executes the end-to-end multi-tool workflow synchronously.

    Enforces selective tool routing to stay inside human interactive latency budgets.
    """
    workflow_start = time.perf_counter()
    signal_id = _generate_signal_id(signal)
    active_client = client if client is not None else get_cerebras_client()
    executed_steps = ["classify_signal"]
    total_tokens = 0
    cumulative_provider_latency_ms = 0.0

    if save_to_db:
        init_db(db_path)

    # Step 1: Cognitive Router Triage (<100ms)
    classification, router_telemetry = classify_market_signal(signal, client=active_client)
    total_tokens += router_telemetry.completion_tokens
    cumulative_provider_latency_ms += router_telemetry.latency_ms

    # Early Exit Path: Ignore or Untracked Entity
    if (
        classification.relevance == "ignore"
        or classification.target_company == "other"
        or classification.processing_path == "ignore"
    ):
        total_time_ms = round((time.perf_counter() - workflow_start) * 1000, 1)
        telemetry = TelemetryMetrics(
            total_duration_ms=total_time_ms,
            classification_ms=router_telemetry.classification_ms,
            tokens_per_second=router_telemetry.tokens_per_second,
            completion_tokens=total_tokens,
            latency_ms=round(cumulative_provider_latency_ms, 1),
            provider=router_telemetry.provider,
        )
        result = SignalWorkflowResult(
            signal_id=signal_id,
            title=signal.title,
            target_company=classification.target_company,
            processing_path="ignore",
            decision_action="ignore",
            risk_level="low",
            confidence=classification.confidence,
            summary=classification.rationale,
            time_horizon="immediate",
            steps_executed=executed_steps,
            telemetry=telemetry,
        )
        if save_to_db:
            log_signal_audit(db_path, result, source=signal.source)
        return result

    # Step 2: Load SQLite Company Memory
    executed_steps.append("load_company_memory")
    company_context = load_company_memory(db_path, classification.target_company)

    # Step 3: Extract Fresh Facts
    executed_steps.append("extract_fresh_facts")
    facts_user_prompt = (
        f"Target Company: {classification.target_company}\n"
        f"Signal Title: {signal.title}\n"
        f"Signal Content: {signal.content}\n"
    )
    facts, facts_metrics = call_structured_cerebras(
        schema_model=MarketSignalFacts,
        user_prompt=facts_user_prompt,
        system_prompt=FACTS_SYSTEM_PROMPT,
        client=active_client,
        max_completion_tokens=400,
        temperature=0.0,
    )
    total_tokens += int(facts_metrics["completion_tokens"])
    cumulative_provider_latency_ms += float(facts_metrics["latency_ms"])

    # Step 4: Conditional Delta Comparison (Skip for quick_update)
    comparison: MarketSignalComparison | None = None
    if classification.processing_path in {"fact_refresh", "full_review"}:
        executed_steps.append("compare_with_prior_decision")
        comparison_user_prompt = (
            f"Company: {classification.target_company}\n"
            f"Previous Decision: {company_context.previous_decision}\n"
            f"Analyst Note: {company_context.analyst_note}\n"
            f"Historical Facts: {company_context.facts}\n"
            f"Fresh Facts: {facts.key_facts}\n"
            f"Metric Changes: {facts.metric_changes}\n"
            f"Signal Sentiment: {facts.signal_sentiment}\n"
        )
        comparison, comp_metrics = call_structured_cerebras(
            schema_model=MarketSignalComparison,
            user_prompt=comparison_user_prompt,
            system_prompt=COMPARISON_SYSTEM_PROMPT,
            client=active_client,
            max_completion_tokens=450,
            temperature=0.0,
        )
        total_tokens += int(comp_metrics["completion_tokens"])
        cumulative_provider_latency_ms += float(comp_metrics["latency_ms"])

    # Step 5: Audited Decision Synthesis
    executed_steps.append("update_decision")
    comparison_text = (
        comparison.model_dump_json(indent=2)
        if comparison is not None
        else "Skipped (Confirmatory Quick Update)"
    )
    decision_user_prompt = (
        f"Company: {classification.target_company}\n"
        f"Signal Title: {signal.title}\n"
        f"Signal Content: {signal.content}\n"
        f"Database Prior Decision: {company_context.previous_decision}\n"
        f"Database Prior Note: {company_context.analyst_note}\n"
        f"Extracted Fresh Facts: {facts.key_facts}\n"
        f"Delta Comparison: {comparison_text}\n"
    )
    decision, dec_metrics = call_structured_cerebras(
        schema_model=MarketSignalDecision,
        user_prompt=decision_user_prompt,
        system_prompt=DECISION_SYSTEM_PROMPT,
        client=active_client,
        max_completion_tokens=450,
        temperature=0.1,
    )
    total_tokens += int(dec_metrics["completion_tokens"])
    cumulative_provider_latency_ms += float(dec_metrics["latency_ms"])

    total_elapsed_sec = time.perf_counter() - workflow_start
    total_time_ms = round(total_elapsed_sec * 1000, 1)
    overall_tps = round(total_tokens / total_elapsed_sec, 1) if total_elapsed_sec > 0 else 0.0

    telemetry = TelemetryMetrics(
        total_duration_ms=total_time_ms,
        classification_ms=router_telemetry.classification_ms,
        tokens_per_second=overall_tps,
        completion_tokens=total_tokens,
        latency_ms=round(cumulative_provider_latency_ms, 1),
        provider=router_telemetry.provider,
    )

    result = SignalWorkflowResult(
        signal_id=signal_id,
        title=signal.title,
        target_company=classification.target_company,
        processing_path=classification.processing_path,
        decision_action=decision.action,
        risk_level=decision.risk_level,
        confidence=decision.confidence,
        summary=decision.summary,
        time_horizon=decision.time_horizon,
        steps_executed=executed_steps,
        telemetry=telemetry,
    )

    if save_to_db:
        with db_connection(db_path) as conn:
            save_company_decision(
                db_path=db_path,
                target_company=classification.target_company,
                decision=decision,
                fact=facts.key_facts[0] if facts.key_facts else signal.title,
                conn=conn,
            )
            log_signal_audit(db_path, result, source=signal.source, conn=conn)

    return result
