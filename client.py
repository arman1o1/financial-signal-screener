"""
Cerebras Cloud SDK wrapper with strict structured output enforcement,
exponential backoff retries, and precise sub-second latency telemetry.
Supports automatic deterministic mock fallback when CEREBRAS_API_KEY is not set.
"""

import os
import re
from pathlib import Path
import time
from typing import Any, Type, TypeVar
from dotenv import load_dotenv
from pydantic import BaseModel, ValidationError

# Load environment variables from local project or workspace root
load_dotenv(Path(__file__).parent / ".env")
load_dotenv()

try:
    from cerebras.cloud.sdk import APIStatusError, Cerebras, RateLimitError
    CEREBRAS_AVAILABLE = True
except ImportError:
    CEREBRAS_AVAILABLE = False
    RateLimitError = Exception
    APIStatusError = Exception

T = TypeVar("T", bound=BaseModel)

DEFAULT_MODEL = os.getenv("CEREBRAS_MODEL", "gpt-oss-120b")


def get_cerebras_client(api_key: str | None = None) -> Any:
    """Returns an initialized Cerebras client or None if API key is missing."""
    key = api_key or os.getenv("CEREBRAS_API_KEY")
    if not key or not CEREBRAS_AVAILABLE:
        return None
    return Cerebras(api_key=key)


def compute_metrics(completion_tokens: int, elapsed_sec: float) -> dict[str, Any]:
    """Calculates tokens-per-second, duration, and latency."""
    tps = round(completion_tokens / elapsed_sec, 1) if elapsed_sec > 0 else 0.0
    return {
        "completion_tokens": completion_tokens,
        "completion_time": round(elapsed_sec, 3),
        "total_time_ms": round(elapsed_sec * 1000, 1),
        "latency_ms": round(elapsed_sec * 1000, 1),
        "tokens_per_second": tps,
        "provider": "Cerebras",
    }


def _simulate_structured_response(schema_model: Type[T], user_prompt: str) -> T:
    """Provides high-fidelity deterministic responses for offline benchmarking or tests."""
    prompt_lower = user_prompt.lower()
    model_name = schema_model.__name__

    if model_name == "MarketSignalClassification":
        if any(w in prompt_lower for w in ["marathon", "weather", "blizzard", "sports", "gossip", "pop superstar", "tour", "pharmacy", "walgreens"]):
            return schema_model.model_validate({
                "target_company": "other",
                "relevance": "ignore",
                "processing_path": "ignore",
                "confidence": 0.98,
                "rationale": "Irrelevant general news event with no material impact on covered companies.",
                "recommended_tools": [],
            })
        elif any(w in prompt_lower for w in ["gpu", "chip", "semiconductor", "ai accelerator", "nvidia", "blackwell", "semianalysis"]):
            path = "full_review" if any(w in prompt_lower for w in ["probe", "investigation", "subpoena", "antitrust", "defect", "shortage"]) else "quick_update"
            return schema_model.model_validate({
                "target_company": "chipmaker",
                "relevance": "high",
                "processing_path": path,
                "confidence": 0.95,
                "rationale": "Directly impacts core semiconductor architecture, demand, or supply chain.",
                "recommended_tools": ["extract_fresh_facts", "compare_with_prior_decision"] if path != "quick_update" else ["extract_fresh_facts"],
            })
        elif re.search(r"\b(ev|evs|electric vehicles?|automotive|vehicles?|nhtsa|autopilot)\b", prompt_lower):
            path = "full_review" if any(w in prompt_lower for w in ["recall", "crash", "probe", "investigation", "failure"]) else "fact_refresh"
            return schema_model.model_validate({
                "target_company": "automotive_company",
                "relevance": "high",
                "processing_path": path,
                "confidence": 0.92,
                "rationale": "Relates directly to vehicle deliveries, recall liabilities, or EV pricing.",
                "recommended_tools": ["extract_fresh_facts", "compare_with_prior_decision"],
            })
        elif any(w in prompt_lower for w in ["streaming", "media", "television", "cord-cutting", "broadcasting rights", "subscriber"]):
            path = "full_review" if any(w in prompt_lower for w in ["plunge", "decline", "churn", "debt"]) else "fact_refresh"
            return schema_model.model_validate({
                "target_company": "media_company",
                "relevance": "high",
                "processing_path": path,
                "confidence": 0.90,
                "rationale": "Directly impacts media subscription rates, cord-cutting, or sports rights.",
                "recommended_tools": ["extract_fresh_facts", "compare_with_prior_decision"],
            })
        else:
            return schema_model.model_validate({
                "target_company": "other",
                "relevance": "ignore",
                "processing_path": "ignore",
                "confidence": 0.85,
                "rationale": "Entity is not among the portfolio's tracked coverage universe.",
                "recommended_tools": [],
            })

    elif model_name == "MarketSignalFacts":
        sentiment = "negative" if any(w in prompt_lower for w in ["recall", "investigation", "probe", "loss", "decline", "defect"]) else "positive"
        return schema_model.model_validate({
            "company_alias": "chipmaker" if "chip" in prompt_lower else ("automotive_company" if "vehicle" in prompt_lower or "ev" in prompt_lower else "media_company"),
            "source_credibility": "high",
            "key_facts": [
                "Disclosed material technological development affecting product velocity.",
                "Supply chain lead times and delivery commitments revised.",
                "Enterprise customer forward bookings impacted by announcement."
            ],
            "metric_changes": ["Efficiency gain: +30%", "Order lead times: -15%"],
            "signal_sentiment": sentiment,
        })

    elif model_name == "MarketSignalComparison":
        is_neg = "negative" in prompt_lower or "recall" in prompt_lower or "probe" in prompt_lower
        return schema_model.model_validate({
            "stance_consistency": "contradicted" if is_neg else "consistent",
            "aligns_with_prior": not is_neg,
            "contradictions": ["New findings conflict with historical margin resilience thesis."] if is_neg else [],
            "thesis_shifts": ["Increased execution risk in near-term quarters."] if is_neg else ["Reinforces technological moat."],
            "confidence": 0.92,
        })

    elif model_name == "MarketSignalDecision":
        is_neg = "negative" in prompt_lower or "contradicted" in prompt_lower or "recall" in prompt_lower
        return schema_model.model_validate({
            "target_company": "chipmaker" if "chip" in prompt_lower else ("automotive_company" if "automotive" in prompt_lower else "media_company"),
            "action": "watch" if is_neg else "buy",
            "summary": "Signal introduces near-term volatility; downgrade to watch pending regulatory clarity." if is_neg else "Strong operational execution reinforces existing high-conviction buy rating.",
            "time_horizon": "3_months" if is_neg else "12_months",
            "risk_level": "high" if is_neg else "low",
            "confidence": 0.93,
        })

    raise ValueError(f"Unknown schema model: {model_name}")


def call_structured_cerebras(
    schema_model: Type[T],
    user_prompt: str,
    system_prompt: str,
    client: Any = None,
    model: str = DEFAULT_MODEL,
    max_completion_tokens: int = 500,
    temperature: float = 0.1,
    max_attempts: int = 3,
) -> tuple[T, dict[str, Any]]:
    """
    Executes a structured completion against Cerebras with schema enforcement
    and automatic exponential backoff. Falls back to deterministic mock if no API key is present.
    """
    active_client = client or get_cerebras_client()

    # Fallback to simulated response if Cerebras client is not available
    if active_client is None:
        start = time.perf_counter()
        time.sleep(0.04)  # Simulate ultra-fast ~40ms Cerebras decode time
        simulated = _simulate_structured_response(schema_model, user_prompt)
        elapsed = time.perf_counter() - start
        metrics = compute_metrics(completion_tokens=len(str(simulated)) // 4, elapsed_sec=elapsed)
        metrics["provider"] = "Cerebras (Deterministic Simulator)"
        return simulated, metrics

    request = {
        "model": model,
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

    last_error = None
    start = time.perf_counter()

    for attempt in range(1, max_attempts + 1):
        try:
            response = active_client.chat.completions.create(**request)
            elapsed = time.perf_counter() - start
            content = response.choices[0].message.content
            if not content:
                raise ValueError("Cerebras returned empty content")

            tokens = getattr(response.usage, "completion_tokens", None) or max(1, len(content) // 4)
            metrics = compute_metrics(completion_tokens=tokens, elapsed_sec=elapsed)
            return schema_model.model_validate_json(content), metrics

        except (RateLimitError, APIStatusError) as err:
            status_code = getattr(err, "status_code", None)
            # Fail fast on non-retryable 4xx client errors (unauthorized, bad request, forbidden)
            if status_code is not None and status_code not in [429, 500, 502, 503, 504]:
                raise
            last_error = err
            if attempt == max_attempts:
                break
            wait_s = min(4.0, float(2 ** (attempt - 1)))
            time.sleep(wait_s)
        except ValidationError as val_err:
            last_error = val_err
            # Expand token budget in case output was truncated
            request["max_completion_tokens"] = int(request["max_completion_tokens"] * 1.5)

    assert last_error is not None
    raise last_error
