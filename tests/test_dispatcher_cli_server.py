"""Unit tests for SSRF-hardened dispatcher, Rich cards, CLI flags, and FastAPI endpoints."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from rich.console import Console

from financial_signal_screener import cli, dispatcher
from financial_signal_screener.models import SignalWorkflowResult, TelemetryMetrics
from financial_signal_screener.server import create_app


def _sample_result() -> SignalWorkflowResult:
    return SignalWorkflowResult(
        signal_id="sig_test_123",
        title="NVIDIA Blackwell Ultra GPU orders accelerate",
        target_company="chipmaker",
        processing_path="quick_update",
        decision_action="buy",
        risk_level="low",
        confidence=0.95,
        summary="Strong operational execution reinforces buy rating.",
        time_horizon="12_months",
        steps_executed=[
            "classify_signal",
            "load_company_memory",
            "extract_fresh_facts",
            "update_decision",
        ],
        telemetry=TelemetryMetrics(
            total_duration_ms=125.4,
            classification_ms=41.0,
            tokens_per_second=1420.5,
            completion_tokens=180,
            latency_ms=121.0,
            provider="Cerebras (Deterministic Simulator)",
        ),
    )


def test_webhook_ssrf_blocks_metadata_loopback_private_and_bad_schemes() -> None:
    """SSRF guard blocks cloud metadata, loopback, RFC 1918 private IPs, and non-HTTP schemes."""
    result = _sample_result()
    blocked_urls = [
        "http://169.254.169.254/latest/meta-data",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://localhost:8080/hook",
        "http://127.0.0.1:8080/hook",
        "http://[::1]:8080/hook",
        "http://10.0.0.5/internal",
        "http://192.168.1.10/hook",
        "http://172.16.0.2/hook",
        "http://[::ffff:127.0.0.1]/hook",
        "http://[64:ff9b::127.0.0.1]/hook",
        "http://[64:ff9b::169.254.169.254]/latest/meta-data",
        "http://224.0.0.1/multicast",
        "http://metadata.google.internal./computeMetadata/v1/",
        "http://127.0.0.1\\@example.com/hook",
        "http://example.com:badport/hook",
        "ftp://example.com/hook",
        "javascript:alert(1)",
    ]
    for url in blocked_urls:
        assert dispatcher.dispatch_webhook(result, webhook_url=url) is False, f"Should block {url}"


def test_webhook_blocks_dns_resolving_to_private_ip(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hostnames that resolve to private/loopback IPs are blocked."""

    def _fake_getaddrinfo(_host: str, _port: Any) -> list[Any]:
        return [(2, 1, 6, "", ("127.0.0.1", 443))]

    monkeypatch.setattr(dispatcher.socket, "getaddrinfo", _fake_getaddrinfo)
    assert dispatcher.is_safe_webhook_url("https://rebind.attacker.example/hook") is False


def test_webhook_dispatches_pinned_ip_without_redirects(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Valid public webhook URLs POST to the pinned IP with Host header and allow_redirects=False."""
    captured: dict[str, Any] = {}

    def _fake_getaddrinfo(_host: str, _port: Any) -> list[Any]:
        return [(2, 1, 6, "", ("93.184.216.34", 443))]

    class _FakeResp:
        status_code = 200

    class _FakeSession:
        def __init__(self) -> None:
            self.trust_env = True
            self.mounted: list[tuple[str, Any]] = []

        def __enter__(self) -> _FakeSession:
            return self

        def __exit__(self, *_args: Any) -> None:
            return None

        def mount(self, prefix: str, adapter: Any) -> None:
            self.mounted.append((prefix, adapter))

        def post(
            self,
            url: str,
            *,
            json: Any,
            headers: dict[str, str],
            timeout: float,
            allow_redirects: bool,
        ) -> _FakeResp:
            captured["url"] = url
            captured["json"] = json
            captured["headers"] = headers
            captured["timeout"] = timeout
            captured["allow_redirects"] = allow_redirects
            captured["trust_env"] = self.trust_env
            captured["mounted"] = self.mounted
            return _FakeResp()

    monkeypatch.setattr(dispatcher.socket, "getaddrinfo", _fake_getaddrinfo)
    monkeypatch.setattr(dispatcher.requests, "Session", _FakeSession)

    ok = dispatcher.dispatch_webhook(
        _sample_result(), webhook_url="https://hooks.example.com/alert"
    )
    assert ok is True
    assert captured["url"] == "https://93.184.216.34/alert"
    assert captured["headers"] == {"Host": "hooks.example.com"}
    assert captured["allow_redirects"] is False
    assert captured["trust_env"] is False
    assert captured["mounted"][0][0] == "https://"
    assert captured["json"]["signal_id"] == "sig_test_123"


def test_render_decision_card_escapes_untrusted_rich_markup() -> None:
    """Bracketed tokens like [Q4] or [/] render literally without raising MarkupError."""
    result = _sample_result().model_copy(
        update={
            "title": "Q4 Earnings [Update] [/] Beat",
            "summary": "Margin [expanded] [/] sharply.",
        }
    )
    rec_console = Console(record=True, width=120)
    dispatcher.render_decision_card(result, verbose=True, target_console=rec_console)
    rendered = rec_console.export_text()
    assert "[Update] [/]" in rendered
    assert "[expanded] [/]" in rendered


def test_render_decision_card_includes_metadata_grid() -> None:
    """Rich decision card renders both the metadata grid and executive summary."""
    rec_console = Console(record=True, width=120)
    dispatcher.render_decision_card(_sample_result(), verbose=True, target_console=rec_console)
    rendered = rec_console.export_text()

    assert "Target Entity:" in rendered
    assert "Execution Path:" in rendered
    assert "Throughput:" in rendered
    assert "1,420.5 tok/s" in rendered
    assert "Executive Summary:" in rendered
    assert "Signal ID: sig_test_123" in rendered


def test_cli_replay_json_and_filter_ticker(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """CLI --replay with --filter-ticker, --no-save, and --json outputs valid filtered JSON."""
    scenarios_file = tmp_path / "mini_scenarios.json"
    scenarios_file.write_text(
        json.dumps(
            [
                {
                    "title": "NVIDIA Blackwell Ultra GPU orders accelerate",
                    "source": "SemiAnalysis",
                    "content": "Datacenter orders up 40%.",
                    "timestamp": "2026-12-22T10:00:00Z",
                },
                {
                    "title": "Metropolitan marathon road closures announced",
                    "source": "City Wire",
                    "content": "Annual race Sunday.",
                    "timestamp": "2026-12-22T10:05:00Z",
                },
            ]
        ),
        encoding="utf-8",
    )
    db_file = tmp_path / "cli_test.sqlite"

    exit_code = cli.main(
        [
            "--replay",
            str(scenarios_file),
            "--filter-ticker",
            "chipmaker",
            "--db",
            str(db_file),
            "--no-save",
            "--json",
        ]
    )
    assert exit_code == 0
    assert not db_file.exists()
    payload = json.loads(capsys.readouterr().out)
    assert len(payload) == 1
    assert payload[0]["target_company"] == "chipmaker"


def test_cli_missing_replay_returns_nonzero_and_keeps_stdout_clean(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Missing replay file returns exit code 1 and emits errors to stderr only."""
    missing_file = tmp_path / "missing.json"
    exit_code = cli.main(["--replay", str(missing_file), "--no-save", "--json"])
    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == ""
    assert "Scenario file not found" in captured.err


def test_fastapi_wildcard_cors_disables_credentials(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ALLOWED_ORIGINS=* disables allow_credentials to avoid reflecting arbitrary origins."""
    monkeypatch.setenv("ALLOWED_ORIGINS", "*")
    app = create_app(db_path=tmp_path / "cors_test.sqlite")
    with TestClient(app) as client:
        resp = client.get("/healthz", headers={"Origin": "https://evil.example"})
    assert resp.status_code == 200
    assert resp.headers.get("access-control-allow-credentials") != "true"


def test_fastapi_server_endpoints_and_404(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """FastAPI factory app serves healthz, company context, 404, signal evaluation, and audit logs."""
    monkeypatch.setenv("CEREBRAS_MODEL", "gpt-oss-120b-test")
    app = create_app(db_path=tmp_path / "api_test.sqlite")

    with TestClient(app) as client:
        res_health = client.get("/healthz")
        assert res_health.status_code == 200
        assert res_health.json()["status"] == "healthy"
        assert res_health.json()["engine"] == "Cerebras gpt-oss-120b-test"

        res_comp = client.get("/api/v1/companies/chipmaker")
        assert res_comp.status_code == 200
        assert res_comp.json()["previous_decision"] == "buy"

        res_missing = client.get("/api/v1/companies/nonexistent_co")
        assert res_missing.status_code == 404

        res_signal = client.post(
            "/api/v1/signal",
            json={
                "title": "Automotive recall announced for 200,000 late-model EVs over battery overheating",
                "source": "AutoNews Wire",
                "content": "Regulators recommend immediate firmware patching.",
                "timestamp": "2026-12-22T11:00:00Z",
            },
        )
        assert res_signal.status_code == 200
        data = res_signal.json()
        assert data["target_company"] == "automotive_company"
        assert data["processing_path"] == "full_review"
        assert data["telemetry"]["total_duration_ms"] <= 1500.0

        res_audit = client.get("/api/v1/audit?limit=5")
        assert res_audit.status_code == 200
        assert len(res_audit.json()) == 1
