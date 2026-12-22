"""Strict domain data contracts for Real-Time Financial Signal & Compliance Screener.

All schemas inherit from ``StructuredModel`` with ``ConfigDict(extra="forbid")`` to guarantee
type-safety and strict JSON Schema validation with Cerebras.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

CompanyAlias = Literal["chipmaker", "automotive_company", "media_company", "other"]
ProcessingPath = Literal["ignore", "quick_update", "fact_refresh", "full_review"]
DecisionAction = Literal["buy", "sell", "watch", "ignore"]
RiskLevel = Literal["low", "medium", "high", "critical"]


class StructuredModel(BaseModel):
    """Base model forbidding undeclared fields for strict JSON schema compliance."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class MarketSignal(StructuredModel):
    """Raw incoming corporate or financial news signal."""

    title: str = Field(
        min_length=1,
        max_length=500,
        description="Headline or title of the market signal",
    )
    source: str = Field(
        default="Newswire",
        max_length=150,
        description="Originating news or filing source",
    )
    content: str = Field(
        default="",
        max_length=20000,
        description="Detailed body text or press release excerpt",
    )
    timestamp: str = Field(
        default="",
        max_length=60,
        description="ISO-8601 or formatted publication timestamp",
    )

    @field_validator("title")
    @classmethod
    def _validate_non_blank_title(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Signal title must not be empty or whitespace")
        return cleaned


class MarketSignalClassification(StructuredModel):
    """Structured output from the cognitive triage router."""

    target_company: CompanyAlias = Field(
        description="Tracked company alias or 'other' for untracked entities"
    )
    relevance: Literal["high", "medium", "low", "ignore"] = Field(
        description="Assessed market relevance of the signal"
    )
    processing_path: ProcessingPath = Field(description="Optimal execution path chosen by router")
    confidence: float = Field(ge=0.0, le=1.0, description="Confidence score from 0.0 to 1.0")
    rationale: str = Field(description="Brief explanation for routing selection")
    recommended_tools: list[str] = Field(
        default_factory=list,
        description="Tools to execute (e.g., extract_fresh_facts, compare_with_prior_decision)",
    )


class MarketSignalFacts(StructuredModel):
    """Structured facts and quantitative deltas extracted from the signal."""

    company_alias: str = Field(description="Entity alias the facts belong to")
    source_credibility: Literal["high", "medium", "low"] = Field(
        description="Credibility rating of the source"
    )
    key_facts: list[str] = Field(description="Extracted concrete bullet facts")
    metric_changes: list[str] = Field(description="Numerical or quantitative changes reported")
    signal_sentiment: Literal["positive", "neutral", "negative", "mixed"] = Field(
        description="Overall market sentiment of the facts"
    )


class MarketSignalComparison(StructuredModel):
    """Structured comparison between fresh facts and previous analyst thesis."""

    stance_consistency: Literal["consistent", "weakened", "contradicted", "neutral"] = Field(
        description="How fresh facts impact current thesis"
    )
    aligns_with_prior: bool = Field(description="True if facts align with prior decision")
    contradictions: list[str] = Field(
        default_factory=list,
        description="Direct contradictions against previous investment thesis",
    )
    thesis_shifts: list[str] = Field(
        default_factory=list,
        description="Shifts in market share, margin profile, or execution risk",
    )
    confidence: float = Field(ge=0.0, le=1.0, description="Confidence in comparison analysis")


class MarketSignalDecision(StructuredModel):
    """Final audited investment rating and risk assessment."""

    target_company: str = Field(description="Evaluated company alias")
    action: DecisionAction = Field(description="Updated analyst recommendation")
    summary: str = Field(description="Executive thesis update for portfolio managers")
    time_horizon: Literal["immediate", "3_months", "12_months", "long_term"] = Field(
        description="Recommended investment time horizon"
    )
    risk_level: RiskLevel = Field(description="Compliance and volatility risk rating")
    confidence: float = Field(ge=0.0, le=1.0, description="Decision confidence from 0.0 to 1.0")


class TelemetryMetrics(StructuredModel):
    """Sub-second telemetry metrics captured across all pipeline stages."""

    total_duration_ms: float = Field(
        ge=0.0, description="End-to-end pipeline wall-clock time in ms"
    )
    classification_ms: float = Field(default=0.0, ge=0.0, description="Router latency in ms")
    tokens_per_second: float = Field(
        default=0.0, ge=0.0, description="Measured decode tokens per second"
    )
    completion_tokens: int = Field(default=0, ge=0, description="Total tokens generated")
    latency_ms: float = Field(
        default=0.0, ge=0.0, description="Cumulative provider API latency in ms"
    )
    provider: str = Field(default="Cerebras", description="Inference engine provider name")


class SignalWorkflowResult(StructuredModel):
    """Consolidated end-to-end result envelope returned to clients and sinks."""

    signal_id: str = Field(description="Unique deterministic signal identifier")
    title: str = Field(description="Original headline")
    target_company: str = Field(description="Target entity evaluated")
    processing_path: ProcessingPath
    decision_action: DecisionAction
    risk_level: RiskLevel
    confidence: float = Field(ge=0.0, le=1.0)
    summary: str = Field(description="Executive thesis update")
    time_horizon: str = Field(description="Investment horizon")
    steps_executed: list[str] = Field(description="List of pipeline steps that actually executed")
    telemetry: TelemetryMetrics


class CompanyMemoryContext(StructuredModel):
    """Historical context loaded from SQLite company_memory table."""

    found_in_db: bool
    target_company: str
    previous_decision: Literal["buy", "sell", "watch", "ignore", "none"]
    last_reviewed_at: str | None = None
    facts: list[str] = Field(default_factory=list)
    analyst_note: str = ""
