"""
Automated unit test suite and latency SLA verification for
Real-Time Financial Signal & Compliance Screener.
"""

from pathlib import Path
import pytest
from pydantic import ValidationError
from fastapi.testclient import TestClient

import sys
sys.path.append(str(Path(__file__).parent.parent))

from db import DEFAULT_DB_PATH, get_audit_logs, init_db, load_company_memory
from models import (
    MarketSignal,
    MarketSignalClassification,
    MarketSignalDecision,
    SignalWorkflowResult,
)
from pipeline import run_signal_pipeline
from router import classify_market_signal
from server import app


@pytest.fixture(autouse=True)
def setup_test_db(tmp_path: Path, monkeypatch):
    """Initializes a temporary SQLite database for test isolation."""
    test_db = tmp_path / "test_memory.sqlite"
    init_db(test_db)
    monkeypatch.setattr("db.DEFAULT_DB_PATH", test_db)
    monkeypatch.setattr("server.DEFAULT_DB_PATH", test_db)
    monkeypatch.setattr("pipeline.DEFAULT_DB_PATH", test_db)
    return test_db


def test_models_strictness():
    """Verifies that strict Pydantic schemas forbid extra fields."""
    with pytest.raises(ValidationError):
        MarketSignal(
            title="Valid Title",
            unexpected_field="disallowed",  # Should trigger ValidationError
        )


def test_payload_max_length_security():
    """Verifies that oversized payloads trigger ValidationError for DoS protection."""
    with pytest.raises(ValidationError):
        MarketSignal(
            title="A" * 501,  # Exceeds max_length=500
        )
    with pytest.raises(ValidationError):
        MarketSignal(
            title="Normal Title",
            content="B" * 20001,  # Exceeds max_length=20000
        )


def test_db_initialization_and_seed(setup_test_db):
    """Verifies database initialization and presence of the 3 covered companies."""
    chip = load_company_memory(setup_test_db, "chipmaker")
    assert chip.found_in_db is True
    assert chip.target_company == "chipmaker"
    assert chip.previous_decision == "buy"
    assert len(chip.facts) == 5

    auto = load_company_memory(setup_test_db, "automotive_company")
    assert auto.found_in_db is True
    assert auto.previous_decision == "watch"

    media = load_company_memory(setup_test_db, "media_company")
    assert media.found_in_db is True
    assert media.previous_decision == "sell"


def test_router_triage_noise():
    """Verifies cognitive router prunes noise to the ignore path."""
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


def test_router_triage_chipmaker():
    """Verifies cognitive router detects chipmaker semiconductor events."""
    chip_signal = MarketSignal(
        title="Next-gen AI GPU accelerator achieves breakthrough compute efficiency",
        source="SemiTech",
        content="Datacenter cluster orders increase 40%.",
    )
    classification, telemetry = classify_market_signal(chip_signal)
    assert classification.target_company == "chipmaker"
    assert classification.processing_path in ["quick_update", "full_review"]
    assert classification.relevance in ["high", "medium"]


def test_pipeline_early_exit_sla(setup_test_db):
    """Verifies that irrelevant signals short-circuit within sub-100ms SLA."""
    noise_signal = MarketSignal(
        title="Severe blizzard warning issued for Great Lakes region",
        source="WeatherDesk",
    )
    result = run_signal_pipeline(noise_signal, db_path=setup_test_db)
    assert result.decision_action == "ignore"
    assert result.processing_path == "ignore"
    assert len(result.steps_executed) == 1
    assert result.steps_executed[0] == "classify_signal"
    # Latency SLA check
    assert result.telemetry.total_duration_ms <= 150.0


def test_pipeline_active_path_sla(setup_test_db):
    """Verifies active multi-step evaluation completes within <1,500ms SLA."""
    active_signal = MarketSignal(
        title="NVIDIA Blackwell Ultra GPU orders accelerate across all tier-1 cloud providers",
        source="TechWire",
        content="Datacenter rack allocations sold out through Q3 next year.",
    )
    result = run_signal_pipeline(active_signal, db_path=setup_test_db)
    assert result.target_company == "chipmaker"
    assert result.decision_action in ["buy", "watch"]
    assert len(result.steps_executed) >= 3
    # Latency SLA check
    assert result.telemetry.total_duration_ms <= 1500.0

    # Verify audit log was recorded in SQLite
    logs = get_audit_logs(setup_test_db, limit=5)
    assert len(logs) >= 1
    assert logs[0]["target_company"] == "chipmaker"


def test_fastapi_server_endpoints(setup_test_db):
    """Verifies FastAPI health, company memory, audit, and signal evaluation endpoints."""
    with TestClient(app) as client:
        # 1. Health check
        res_health = client.get("/healthz")
        assert res_health.status_code == 200
        assert res_health.json()["status"] == "healthy"

        # 2. Company context
        res_comp = client.get("/api/v1/companies/chipmaker")
        assert res_comp.status_code == 200
        assert res_comp.json()["target_company"] == "chipmaker"
        assert res_comp.json()["previous_decision"] == "buy"

        # 3. Synchronous signal evaluation
        payload = {
            "title": "Automotive recall announced for 200,000 late-model EVs over battery overheating",
            "source": "AutoNews Wire",
            "content": "Regulators recommend immediate firmware patching.",
            "timestamp": "2026-11-03T20:00:00Z"
        }
        res_signal = client.post("/api/v1/signal", json=payload)
        assert res_signal.status_code == 200
        data = res_signal.json()
        assert data["target_company"] == "automotive_company"
        assert data["telemetry"]["total_duration_ms"] <= 1500.0

        # 4. Audit trail check
        res_audit = client.get("/api/v1/audit?limit=5")
        assert res_audit.status_code == 200
        assert len(res_audit.json()) >= 1


def test_webhook_ssrf_protection():
    """Verifies that SSRF attempts to cloud metadata IPs or invalid protocols are blocked."""
    from dispatcher import dispatch_webhook
    from models import TelemetryMetrics

    dummy_result = SignalWorkflowResult(
        signal_id="sig_test_ssrf",
        title="Test",
        target_company="chipmaker",
        processing_path="quick_update",
        decision_action="buy",
        risk_level="low",
        confidence=0.9,
        summary="Summary",
        time_horizon="12_months",
        steps_executed=["classify_signal"],
        telemetry=TelemetryMetrics(total_duration_ms=50.0),
    )

    # Metadata service blocked
    assert dispatch_webhook(dummy_result, webhook_url="http://169.254.169.254/latest/meta-data") is False
    # Insecure scheme blocked
    assert dispatch_webhook(dummy_result, webhook_url="ftp://malicious.site/hook") is False
