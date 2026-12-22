"""Core unit tests for domain models, SQLite storage, cognitive router, and pipeline SLA."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from financial_signal_screener.client import _infer_company_alias
from financial_signal_screener.db import (
    get_audit_logs,
    init_db,
    load_company_memory,
    seed_default_companies,
)
from financial_signal_screener.models import CompanyMemoryContext, MarketSignal, TelemetryMetrics
from financial_signal_screener.pipeline import run_signal_pipeline
from financial_signal_screener.router import classify_market_signal


@pytest.fixture
def isolated_db(tmp_path: Path) -> Path:
    """Initializes a temporary SQLite database for test isolation."""
    test_db = tmp_path / "test_memory.sqlite"
    init_db(test_db)
    return test_db


def test_models_strictness() -> None:
    """Strict Pydantic schemas forbid undeclared fields."""
    with pytest.raises(ValidationError):
        MarketSignal(
            title="Valid Title",
            unexpected_field="disallowed",  # type: ignore[call-arg]
        )


def test_models_reject_blank_title() -> None:
    """Empty or whitespace-only titles are rejected."""
    with pytest.raises(ValidationError):
        MarketSignal(title="")
    with pytest.raises(ValidationError):
        MarketSignal(title="   \t\n  ")


def test_payload_max_length_security() -> None:
    """Oversized payloads trigger ValidationError for DoS protection."""
    with pytest.raises(ValidationError):
        MarketSignal(title="A" * 501)
    with pytest.raises(ValidationError):
        MarketSignal(title="Normal Title", content="B" * 20001)


def test_db_initialization_and_idempotent_seed(isolated_db: Path) -> None:
    """Database initializes WAL storage and seeds the 3 covered companies idempotently."""
    seed_default_companies(isolated_db)  # Second call should not duplicate rows

    chip = load_company_memory(isolated_db, "chipmaker", limit=20)
    assert chip.found_in_db is True
    assert chip.target_company == "chipmaker"
    assert chip.previous_decision == "buy"
    assert len(chip.facts) == 5

    auto = load_company_memory(isolated_db, "automotive_company")
    assert auto.found_in_db is True
    assert auto.previous_decision == "watch"

    media = load_company_memory(isolated_db, "media_company")
    assert media.found_in_db is True
    assert media.previous_decision == "sell"

    untracked = load_company_memory(isolated_db, "other")
    assert untracked.found_in_db is False
    assert untracked.previous_decision == "none"


def test_simulator_entity_inference_avoids_ev_substring_collision() -> None:
    """Entity inference parses explicit headers and avoids matching 'ev' inside 'previous'/'review'."""
    prompt = (
        "Company: media_company\n"
        "Database Prior Decision: sell\n"
        "Previous review noted streaming revenue headwinds.\n"
    )
    assert _infer_company_alias(prompt) == "media_company"


def test_router_triage_noise() -> None:
    """Cognitive router prunes noise to the ignore path."""
    noise_signal = MarketSignal(
        title="Downtown marathon announces road closures for race weekend",
        source="City News",
        content="Streets will be blocked on Sunday morning.",
    )
    classification, telemetry = classify_market_signal(noise_signal)
    assert classification.processing_path == "ignore"
    assert classification.target_company == "other"
    assert classification.relevance == "ignore"
    assert telemetry.classification_ms <= 150.0


def test_router_triage_all_tracked_companies() -> None:
    """Cognitive router maps chipmaker, automotive_company, and media_company accurately."""
    chip_sig = MarketSignal(
        title="Next-gen AI GPU accelerator achieves breakthrough compute efficiency",
        source="SemiTech",
        content="Datacenter cluster orders increase 40%.",
    )
    cls_chip, _ = classify_market_signal(chip_sig)
    assert cls_chip.target_company == "chipmaker"
    assert cls_chip.processing_path == "quick_update"

    auto_sig = MarketSignal(
        title="NHTSA opens safety recall probe covering 350,000 electric vehicles",
        source="AutoWire",
    )
    cls_auto, _ = classify_market_signal(auto_sig)
    assert cls_auto.target_company == "automotive_company"
    assert cls_auto.processing_path == "full_review"

    media_sig = MarketSignal(
        title="Streaming platform renews broadcasting rights for $4.2B",
        source="Sports Business",
    )
    cls_media, _ = classify_market_signal(media_sig)
    assert cls_media.target_company == "media_company"
    assert cls_media.processing_path == "fact_refresh"


def test_pipeline_early_exit_sla(isolated_db: Path) -> None:
    """Irrelevant signals short-circuit after triage within SLA."""
    noise_signal = MarketSignal(
        title="Severe blizzard warning issued for Great Lakes region",
        source="WeatherDesk",
    )
    result = run_signal_pipeline(noise_signal, db_path=isolated_db)
    assert result.decision_action == "ignore"
    assert result.processing_path == "ignore"
    assert result.steps_executed == ["classify_signal"]
    assert result.telemetry.total_duration_ms <= 150.0


def test_pipeline_quick_update_skips_comparison(isolated_db: Path) -> None:
    """Confirmatory chipmaker signal skips compare_with_prior_decision and stays within SLA."""
    active_signal = MarketSignal(
        title="NVIDIA Blackwell Ultra GPU orders accelerate across all tier-1 cloud providers",
        source="TechWire",
        content="Datacenter rack allocations sold out through Q3 next year.",
    )
    result = run_signal_pipeline(active_signal, db_path=isolated_db)
    assert result.target_company == "chipmaker"
    assert result.processing_path == "quick_update"
    assert result.decision_action == "buy"
    assert "compare_with_prior_decision" not in result.steps_executed
    assert result.steps_executed == [
        "classify_signal",
        "load_company_memory",
        "extract_fresh_facts",
        "update_decision",
    ]
    assert result.telemetry.total_duration_ms <= 1500.0
    assert result.telemetry.latency_ms <= result.telemetry.total_duration_ms + 5.0

    logs = get_audit_logs(isolated_db, limit=5)
    assert len(logs) == 1
    assert logs[0]["target_company"] == "chipmaker"


def test_models_reject_non_finite_telemetry_and_allow_ignore_memory() -> None:
    """TelemetryMetrics rejects NaN/Inf/negative values; CompanyMemoryContext allows 'ignore'."""
    with pytest.raises(ValidationError):
        TelemetryMetrics(total_duration_ms=float("nan"))
    with pytest.raises(ValidationError):
        TelemetryMetrics(total_duration_ms=10.0, latency_ms=float("inf"))
    with pytest.raises(ValidationError):
        TelemetryMetrics(total_duration_ms=-1.0)

    ctx = CompanyMemoryContext(
        found_in_db=True,
        target_company="chipmaker",
        previous_decision="ignore",
    )
    assert ctx.previous_decision == "ignore"


def test_db_read_only_missing_file_and_non_positive_limit(tmp_path: Path) -> None:
    """read_only=True raises FileNotFoundError on missing DB; non-positive limits return empty."""
    from financial_signal_screener.db import get_connection

    missing = tmp_path / "does_not_exist.sqlite"
    with pytest.raises(FileNotFoundError):
        get_connection(missing, read_only=True)
    assert not missing.exists()

    special_dir = tmp_path / "dir#hash spaces"
    special_db = special_dir / "mem.sqlite"
    init_db(special_db)
    assert load_company_memory(special_db, "chipmaker", limit=0).found_in_db is False
    assert load_company_memory(special_db, "chipmaker", limit=-1).facts == []
    assert load_company_memory(special_db, "chipmaker", limit=2).found_in_db is True
    assert get_audit_logs(special_db, limit=0) == []


def test_pipeline_initializes_preexisting_empty_db_file(tmp_path: Path) -> None:
    """A pre-created 0-byte SQLite file is still initialized before querying."""
    empty_db = tmp_path / "empty.sqlite"
    empty_db.touch()
    signal = MarketSignal(
        title="DOJ issues antitrust subpoenas targeting AI chip bundling practices",
        source="Bloomberg",
        content="Federal regulators expand semiconductor dominance probe.",
    )
    result = run_signal_pipeline(signal, db_path=empty_db)
    assert result.target_company == "chipmaker"
    assert len(get_audit_logs(empty_db, limit=5)) == 1


def test_pipeline_full_review_runs_comparison_and_auto_inits_db(tmp_path: Path) -> None:
    """Adverse signal executes full_review including delta comparison and auto-inits missing DB."""
    fresh_db = tmp_path / "auto_created.sqlite"
    adverse_signal = MarketSignal(
        title="DOJ issues antitrust subpoenas targeting AI chip bundling practices",
        source="Bloomberg",
        content="Federal regulators expand semiconductor dominance probe.",
    )
    result = run_signal_pipeline(adverse_signal, db_path=fresh_db)
    assert result.target_company == "chipmaker"
    assert result.processing_path == "full_review"
    assert "compare_with_prior_decision" in result.steps_executed
    assert result.decision_action == "watch"
    assert result.risk_level == "high"
    assert fresh_db.exists()
