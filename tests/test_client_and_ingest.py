"""Unit tests for Cerebras client retry/backoff logic and RSS feed ingestion."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
import requests

import financial_signal_screener.client as client_mod
import financial_signal_screener.ingest_rss as rss_mod
from financial_signal_screener.models import MarketSignalClassification


class _StubAPIError(Exception):
    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code


def _make_completion(content: str, completion_tokens: int = 42) -> Any:
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
        usage=SimpleNamespace(completion_tokens=completion_tokens),
    )


def test_cerebras_retry_on_rate_limit_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    """429 rate-limit errors trigger retry and succeed on subsequent attempt."""
    monkeypatch.setattr(client_mod, "RateLimitError", _StubAPIError)
    monkeypatch.setattr(client_mod, "APIStatusError", _StubAPIError)
    monkeypatch.setattr(client_mod.time, "sleep", lambda _s: None)

    valid_json = MarketSignalClassification(
        target_company="chipmaker",
        relevance="high",
        processing_path="quick_update",
        confidence=0.95,
        rationale="Strong datacenter GPU demand.",
        recommended_tools=["extract_fresh_facts"],
    ).model_dump_json()

    attempts = {"count": 0}

    class _FakeCompletions:
        def create(self, **kwargs: Any) -> Any:
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise _StubAPIError("rate limited", status_code=429)
            return _make_completion(valid_json, completion_tokens=55)

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions()))

    parsed, metrics = client_mod.call_structured_cerebras(
        schema_model=MarketSignalClassification,
        user_prompt="GPU orders up",
        system_prompt="Route signal",
        client=fake_client,
        max_attempts=3,
    )
    assert attempts["count"] == 2
    assert parsed.target_company == "chipmaker"
    assert metrics["completion_tokens"] == 55
    assert metrics["provider"] == "Cerebras"


def test_cerebras_fail_fast_on_401(monkeypatch: pytest.MonkeyPatch) -> None:
    """Non-retryable 4xx errors fail immediately without retrying."""
    monkeypatch.setattr(client_mod, "RateLimitError", _StubAPIError)
    monkeypatch.setattr(client_mod, "APIStatusError", _StubAPIError)

    attempts = {"count": 0}

    class _FakeCompletions:
        def create(self, **kwargs: Any) -> Any:
            attempts["count"] += 1
            raise _StubAPIError("unauthorized", status_code=401)

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions()))

    with pytest.raises(_StubAPIError):
        client_mod.call_structured_cerebras(
            schema_model=MarketSignalClassification,
            user_prompt="test",
            system_prompt="test",
            client=fake_client,
            max_attempts=3,
        )
    assert attempts["count"] == 1


def test_cerebras_expands_token_budget_on_validation_error() -> None:
    """Truncated JSON responses trigger token budget expansion and retry."""
    seen_budgets: list[int] = []
    valid_json = MarketSignalClassification(
        target_company="other",
        relevance="ignore",
        processing_path="ignore",
        confidence=0.99,
        rationale="Noise.",
        recommended_tools=[],
    ).model_dump_json()

    class _FakeCompletions:
        def create(self, **kwargs: Any) -> Any:
            seen_budgets.append(int(kwargs["max_completion_tokens"]))
            if len(seen_budgets) == 1:
                return _make_completion('{"target_company": "other"')  # Truncated JSON
            return _make_completion(valid_json)

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions()))

    parsed, _ = client_mod.call_structured_cerebras(
        schema_model=MarketSignalClassification,
        user_prompt="Noise",
        system_prompt="Route",
        client=fake_client,
        max_completion_tokens=100,
        max_attempts=2,
    )
    assert parsed.processing_path == "ignore"
    assert seen_budgets == [100, 150]


def test_rss_parse_sanitizes_html_and_clamps_lengths() -> None:
    """RSS parser strips HTML tags, skips empty titles, and clamps oversized fields."""
    entries = [
        {"title": "   ", "summary": "Ignored entry without title"},
        {
            "title": "<b>Q4 Earnings</b> &amp; " + ("X" * 600),
            "summary": "<p>Revenue jumped <strong>22%</strong></p> " + ("Y" * 21000),
            "published": "2026-12-22T10:00:00Z",
        },
    ]
    signals = rss_mod.parse_feed_entries(entries, "Yahoo Finance")
    assert len(signals) == 1
    assert len(signals[0].title) <= 500
    assert "<b>" not in signals[0].title
    assert "&" in signals[0].title
    assert "<p>" not in signals[0].content
    assert len(signals[0].content) <= 20000


def test_cerebras_default_model_dynamic_and_edge_cases(monkeypatch: pytest.MonkeyPatch) -> None:
    """get_default_model reflects runtime env changes; empty choices raise and 0 tokens stay 0."""
    monkeypatch.setenv("CEREBRAS_MODEL", "custom-model")
    assert client_mod.get_default_model() == "custom-model"
    monkeypatch.setenv("CEREBRAS_MODEL", "")
    assert client_mod.get_default_model() == "gpt-oss-120b"
    monkeypatch.delenv("CEREBRAS_MODEL", raising=False)
    assert client_mod.get_default_model() == "gpt-oss-120b"

    valid_json = MarketSignalClassification(
        target_company="other",
        relevance="ignore",
        processing_path="ignore",
        confidence=0.9,
        rationale="Noise.",
        recommended_tools=[],
    ).model_dump_json()

    empty_choices_client = SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(
                create=lambda **_kw: SimpleNamespace(choices=[], usage=None)
            )
        )
    )
    with pytest.raises(ValueError, match="no completion choices"):
        client_mod.call_structured_cerebras(
            schema_model=MarketSignalClassification,
            user_prompt="Noise",
            system_prompt="Route",
            client=empty_choices_client,
        )

    zero_token_client = SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(
                create=lambda **_kw: _make_completion(valid_json, completion_tokens=0)
            )
        )
    )
    _, metrics = client_mod.call_structured_cerebras(
        schema_model=MarketSignalClassification,
        user_prompt="Noise",
        system_prompt="Route",
        client=zero_token_client,
    )
    assert metrics["completion_tokens"] == 0


def test_simulator_facts_detects_subpoena_without_substring_false_positive() -> None:
    """MarketSignalFacts flags subpoena as negative and ignores 'loss' inside 'colossal'."""
    from financial_signal_screener.models import MarketSignalFacts

    neg_facts = client_mod._simulate_structured_response(
        MarketSignalFacts,
        "Target Company: chipmaker\nSignal Title: DOJ issues subpoena over bundling.",
    )
    assert neg_facts.signal_sentiment == "negative"

    pos_facts = client_mod._simulate_structured_response(
        MarketSignalFacts,
        "Target Company: chipmaker\nSignal Title: Colossal GPU demand surge reported.",
    )
    assert pos_facts.signal_sentiment == "positive"


def test_rss_preserves_numeric_comparisons_and_strips_scripts() -> None:
    """_clean_text removes script blocks without eating '<5% ... >10%' comparisons."""
    entries = [
        {"title": "   ", "summary": "blank"},
        {
            "title": "Margins <5% and growth >10%<script>alert(1)</script>",
            "summary": "<style>.x{color:red}</style><p>Q4 EPS beat</p>",
            "published": "2026-12-22T10:00:00Z",
        },
    ]
    signals = rss_mod.parse_feed_entries(entries, "Newswire")
    assert len(signals) == 1
    assert "<5%" in signals[0].title
    assert ">10%" in signals[0].title
    assert "alert(1)" not in signals[0].title
    assert ".x{color:red}" not in signals[0].content
    assert signals[0].content == "Q4 EPS beat"


def test_fetch_live_signals_slices_after_dropping_blank_titles(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Blank-title RSS entries before limit do not cause under-fetching."""

    class _FakeResp:
        status_code = 200
        content = b"<rss/>"

    class _FakeFeedParser:
        @staticmethod
        def parse(_content: bytes) -> Any:
            return SimpleNamespace(
                entries=[
                    {"title": "   ", "summary": "skip"},
                    {"title": "Valid Headline 1", "summary": "ok"},
                    {"title": "Valid Headline 2", "summary": "ok"},
                ]
            )

    monkeypatch.setattr(rss_mod, "feedparser", _FakeFeedParser)
    monkeypatch.setattr(rss_mod.requests, "get", lambda *_a, **_kw: _FakeResp())
    signals = rss_mod.fetch_live_signals(limit=2)
    assert [s.title for s in signals] == ["Valid Headline 1", "Valid Headline 2"]


def test_fetch_live_signals_falls_back_on_network_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """Network failures gracefully return curated offline fallback signals."""

    def _raise_timeout(*_args: Any, **_kwargs: Any) -> Any:
        raise requests.Timeout("simulated network timeout")

    monkeypatch.setattr(rss_mod.requests, "get", _raise_timeout)
    signals = rss_mod.fetch_live_signals(limit=3)
    assert len(signals) == 3
    assert all(sig.title for sig in signals)
