"""Cerebras Cloud SDK wrapper with strict structured output enforcement,
exponential backoff retries, and precise sub-second latency telemetry.

Supports automatic deterministic simulator fallback when ``CEREBRAS_API_KEY`` is unset.
"""

from __future__ import annotations

import os
import re
import time
from typing import Any, TypeVar

from dotenv import load_dotenv
from pydantic import BaseModel, ValidationError

load_dotenv()

try:
    from cerebras.cloud.sdk import APIStatusError, Cerebras, RateLimitError

    CEREBRAS_AVAILABLE = True
except ImportError:  # pragma: no cover - optional in offline environments
    CEREBRAS_AVAILABLE = False
    Cerebras = None  # type: ignore[misc, assignment]

    class RateLimitError(Exception):  # type: ignore[no-redef]
        """Fallback sentinel when cerebras-cloud-sdk is not installed."""

    class APIStatusError(Exception):  # type: ignore[no-redef]
        """Fallback sentinel when cerebras-cloud-sdk is not installed."""


T = TypeVar("T", bound=BaseModel)

DEFAULT_MODEL = "gpt-oss-120b"
DEFAULT_REQUEST_TIMEOUT_S = 5.0
MAX_COMPLETION_TOKENS_CAP = 2048
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})

_TARGET_COMPANY_RE = re.compile(
    r"(?:target\s+company|company)\s*:\s*(chipmaker|automotive_company|media_company|other)\b",
    re.IGNORECASE,
)
_AUTO_RE = re.compile(
    r"\b(ev|evs|electric vehicles?|automotive|vehicles?|nhtsa|autopilot)\b",
    re.IGNORECASE,
)
_CHIP_RE = re.compile(
    r"\b(gpu|gpus|chip|chips|chipmaker|semiconductor|ai accelerator|nvidia|blackwell|semianalysis|wafer|fab)\b",
    re.IGNORECASE,
)
_MEDIA_RE = re.compile(
    r"\b(streaming|media|media_company|television|cord-cutting|broadcasting rights|subscriber|box office)\b",
    re.IGNORECASE,
)
_NOISE_RE = re.compile(
    r"\b(marathon|weather|blizzard|gossip|pop superstar|tour|pharmacy|walgreens)\b",
    re.IGNORECASE,
)
_ADVERSE_RE = re.compile(
    r"\b(recall|investigation|probe|subpoena|antitrust|shortage|loss|decline|defect|plunge)\b",
    re.IGNORECASE,
)


def get_default_model() -> str:
    """Returns the configured Cerebras model name dynamically."""
    return os.getenv("CEREBRAS_MODEL") or DEFAULT_MODEL


def get_cerebras_client(
    api_key: str | None = None,
    timeout: float = DEFAULT_REQUEST_TIMEOUT_S,
) -> Any:
    """Returns an initialized Cerebras client or ``None`` if API key/SDK is unavailable."""
    key = api_key or os.getenv("CEREBRAS_API_KEY")
    if not key or not CEREBRAS_AVAILABLE or Cerebras is None:
        return None
    # Disable SDK internal retries so call_structured_cerebras owns the single retry budget.
    return Cerebras(api_key=key, timeout=timeout, max_retries=0)


def compute_metrics(completion_tokens: int, elapsed_sec: float) -> dict[str, Any]:
    """Calculates tokens-per-second, duration, and provider latency metrics."""
    tps = round(completion_tokens / elapsed_sec, 1) if elapsed_sec > 0 else 0.0
    duration_ms = round(elapsed_sec * 1000, 1)
    return {
        "completion_tokens": completion_tokens,
        "completion_time": round(elapsed_sec, 3),
        "total_time_ms": duration_ms,
        "latency_ms": duration_ms,
        "tokens_per_second": tps,
        "provider": "Cerebras",
    }


def _infer_company_alias(user_prompt: str) -> str:
    """Extracts the company alias from an explicit header or word-boundary keyword match."""
    header_match = _TARGET_COMPANY_RE.search(user_prompt)
    if header_match:
        return header_match.group(1).lower()

    if _CHIP_RE.search(user_prompt):
        return "chipmaker"
    if _AUTO_RE.search(user_prompt):
        return "automotive_company"
    if _MEDIA_RE.search(user_prompt):
        return "media_company"
    return "other"


def _simulate_structured_response(schema_model: type[T], user_prompt: str) -> T:
    """Provides deterministic responses for offline benchmarking and tests."""
    prompt_lower = user_prompt.lower()
    model_name = schema_model.__name__

    if model_name == "MarketSignalClassification":
        if _NOISE_RE.search(prompt_lower):
            return schema_model.model_validate(
                {
                    "target_company": "other",
                    "relevance": "ignore",
                    "processing_path": "ignore",
                    "confidence": 0.98,
                    "rationale": (
                        "Irrelevant general news event with no material impact on covered companies."
                    ),
                    "recommended_tools": [],
                }
            )
        if _CHIP_RE.search(prompt_lower):
            adverse = any(
                w in prompt_lower
                for w in ("probe", "investigation", "subpoena", "antitrust", "defect", "shortage")
            )
            path = "full_review" if adverse else "quick_update"
            tools = (
                ["extract_fresh_facts", "compare_with_prior_decision"]
                if path != "quick_update"
                else ["extract_fresh_facts"]
            )
            return schema_model.model_validate(
                {
                    "target_company": "chipmaker",
                    "relevance": "high",
                    "processing_path": path,
                    "confidence": 0.95,
                    "rationale": (
                        "Directly impacts core semiconductor architecture, demand, or supply chain."
                    ),
                    "recommended_tools": tools,
                }
            )
        if _AUTO_RE.search(prompt_lower):
            adverse = any(
                w in prompt_lower for w in ("recall", "crash", "probe", "investigation", "failure")
            )
            path = "full_review" if adverse else "fact_refresh"
            return schema_model.model_validate(
                {
                    "target_company": "automotive_company",
                    "relevance": "high",
                    "processing_path": path,
                    "confidence": 0.92,
                    "rationale": (
                        "Relates directly to vehicle deliveries, recall liabilities, or EV pricing."
                    ),
                    "recommended_tools": ["extract_fresh_facts", "compare_with_prior_decision"],
                }
            )
        if _MEDIA_RE.search(prompt_lower):
            adverse = any(w in prompt_lower for w in ("plunge", "decline", "churn", "debt"))
            path = "full_review" if adverse else "fact_refresh"
            return schema_model.model_validate(
                {
                    "target_company": "media_company",
                    "relevance": "high",
                    "processing_path": path,
                    "confidence": 0.90,
                    "rationale": (
                        "Directly impacts media subscription rates, cord-cutting, or sports rights."
                    ),
                    "recommended_tools": ["extract_fresh_facts", "compare_with_prior_decision"],
                }
            )
        return schema_model.model_validate(
            {
                "target_company": "other",
                "relevance": "ignore",
                "processing_path": "ignore",
                "confidence": 0.85,
                "rationale": "Entity is not among the portfolio's tracked coverage universe.",
                "recommended_tools": [],
            }
        )

    if model_name == "MarketSignalFacts":
        adverse = bool(_ADVERSE_RE.search(user_prompt))
        sentiment = "negative" if adverse else "positive"
        company_alias = _infer_company_alias(user_prompt)
        return schema_model.model_validate(
            {
                "company_alias": company_alias,
                "source_credibility": "high",
                "key_facts": [
                    "Disclosed material technological development affecting product velocity.",
                    "Supply chain lead times and delivery commitments revised.",
                    "Enterprise customer forward bookings impacted by announcement.",
                ],
                "metric_changes": ["Efficiency gain: +30%", "Order lead times: -15%"],
                "signal_sentiment": sentiment,
            }
        )

    if model_name == "MarketSignalComparison":
        is_neg = any(
            w in prompt_lower for w in ("negative", "recall", "probe", "plunge", "subpoena")
        )
        return schema_model.model_validate(
            {
                "stance_consistency": "contradicted" if is_neg else "consistent",
                "aligns_with_prior": not is_neg,
                "contradictions": (
                    ["New findings conflict with historical margin resilience thesis."]
                    if is_neg
                    else []
                ),
                "thesis_shifts": (
                    ["Increased execution risk in near-term quarters."]
                    if is_neg
                    else ["Reinforces technological moat."]
                ),
                "confidence": 0.92,
            }
        )

    if model_name == "MarketSignalDecision":
        is_neg = any(
            w in prompt_lower
            for w in ("negative", "contradicted", "recall", "probe", "plunge", "subpoena")
        )
        company_alias = _infer_company_alias(user_prompt)
        return schema_model.model_validate(
            {
                "target_company": company_alias,
                "action": "watch" if is_neg else "buy",
                "summary": (
                    "Signal introduces near-term volatility; downgrade to watch pending regulatory clarity."
                    if is_neg
                    else "Strong operational execution reinforces existing high-conviction buy rating."
                ),
                "time_horizon": "3_months" if is_neg else "12_months",
                "risk_level": "high" if is_neg else "low",
                "confidence": 0.93,
            }
        )

    raise ValueError(f"Unknown schema model: {model_name}")


def call_structured_cerebras(
    schema_model: type[T],
    user_prompt: str,
    system_prompt: str,
    client: Any = None,
    model: str | None = None,
    max_completion_tokens: int = 500,
    temperature: float = 0.1,
    max_attempts: int = 3,
    simulate_delay_s: float = 0.04,
) -> tuple[T, dict[str, Any]]:
    """Executes a structured completion against Cerebras with schema enforcement
    and exponential backoff. Falls back to deterministic simulator if no API key is set.
    """
    active_client = client if client is not None else get_cerebras_client()

    if active_client is None:
        start = time.perf_counter()
        if simulate_delay_s > 0:
            time.sleep(simulate_delay_s)
        simulated = _simulate_structured_response(schema_model, user_prompt)
        elapsed = time.perf_counter() - start
        metrics = compute_metrics(
            completion_tokens=max(1, len(simulated.model_dump_json()) // 4),
            elapsed_sec=elapsed,
        )
        metrics["provider"] = "Cerebras (Deterministic Simulator)"
        return simulated, metrics

    request: dict[str, Any] = {
        "model": model or get_default_model(),
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "max_completion_tokens": max_completion_tokens,
        "temperature": temperature,
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": schema_model.__name__.lower(),
                "strict": True,
                "schema": schema_model.model_json_schema(),
            },
        },
    }

    last_error: Exception | None = None

    for attempt in range(1, max_attempts + 1):
        try:
            call_start = time.perf_counter()
            response = active_client.chat.completions.create(**request)
            elapsed = time.perf_counter() - call_start
            if not response.choices:
                raise ValueError("Cerebras returned no completion choices")
            content = response.choices[0].message.content
            if not content:
                raise ValueError("Cerebras returned empty content")

            usage = getattr(response, "usage", None)
            raw_tokens = getattr(usage, "completion_tokens", None)
            tokens = int(raw_tokens) if raw_tokens is not None else max(1, len(content) // 4)
            metrics = compute_metrics(completion_tokens=tokens, elapsed_sec=elapsed)
            return schema_model.model_validate_json(content), metrics

        except ValidationError as val_err:
            last_error = val_err
            current_budget = int(request["max_completion_tokens"])
            request["max_completion_tokens"] = min(
                max(current_budget + 1, int(current_budget * 1.5)),
                MAX_COMPLETION_TOKENS_CAP,
            )
        except (RateLimitError, APIStatusError) as err:
            status_code = getattr(err, "status_code", None)
            if status_code is not None and status_code not in RETRYABLE_STATUS_CODES:
                raise
            last_error = err
            if attempt == max_attempts:
                break
            wait_s = min(4.0, float(2 ** (attempt - 1)))
            time.sleep(wait_s)

    if last_error is not None:
        raise last_error
    raise RuntimeError("Structured Cerebras call failed without capturing an exception")
