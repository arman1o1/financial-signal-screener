"""Live RSS ingestion module for SEC EDGAR filings and Yahoo Finance news.

Includes resilient timeouts, HTML sanitization, field-length clamping, and curated fallback feeds.
"""

from __future__ import annotations

import html
import logging
import re
from collections.abc import Iterable, Mapping
from datetime import datetime, timezone
from typing import Any

import requests

from financial_signal_screener.models import MarketSignal

try:
    import feedparser
except ImportError:  # pragma: no cover - optional when running offline replay only
    feedparser = None

logger = logging.getLogger(__name__)

SEC_EDGAR_8K_URL = (
    "https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=8-K&count=20&output=atom"
)
YAHOO_FINANCE_RSS = "https://finance.yahoo.com/news/rssindex"

REQUEST_HEADERS = {
    "User-Agent": "ResearchDeskComplianceBot/1.0 (contact@researchdesk.local)",
}

_SCRIPT_STYLE_RE = re.compile(
    r"<(script|style)\b[^>]*>.*?</\1\s*>",
    re.IGNORECASE | re.DOTALL,
)
_HTML_TAG_RE = re.compile(r"</?[a-zA-Z][^>]*>")
_WHITESPACE_RE = re.compile(r"\s+")


def _clean_text(raw: Any, max_length: int) -> str:
    """Strips HTML tags/scripts, normalizes whitespace, and clamps text to ``max_length``."""
    text = html.unescape(str(raw or ""))
    text = _SCRIPT_STYLE_RE.sub(" ", text)
    text = _HTML_TAG_RE.sub(" ", text)
    text = _WHITESPACE_RE.sub(" ", text).strip()
    if len(text) > max_length:
        return text[:max_length].rstrip()
    return text


def parse_feed_entries(
    entries: Iterable[Mapping[str, Any]],
    source_label: str,
) -> list[MarketSignal]:
    """Converts raw RSS entries into validated ``MarketSignal`` objects."""
    signals: list[MarketSignal] = []
    safe_source = _clean_text(source_label, 150) or "Newswire"

    for entry in entries:
        title = _clean_text(entry.get("title", ""), 500)
        if not title:
            continue

        raw_summary = entry.get("summary", "") or entry.get("description", "")
        summary = _clean_text(raw_summary, 20000)
        raw_published = entry.get("published", "") or datetime.now(timezone.utc).isoformat()
        published = _clean_text(raw_published, 60)

        signals.append(
            MarketSignal(
                title=title,
                source=safe_source,
                content=summary,
                timestamp=published,
            )
        )
    return signals


def _fallback_signals() -> list[MarketSignal]:
    """Returns curated offline signals spanning tracked entities and noise."""
    now = datetime.now(timezone.utc).isoformat()
    return [
        MarketSignal(
            title="Semiconductor Giant Unveils 2nm Wafer Fab Expansion in Phoenix",
            source="Newswire Fallback",
            content=(
                "Company announces $12B capital expenditure expansion to support "
                "next-gen AI accelerator packaging."
            ),
            timestamp=now,
        ),
        MarketSignal(
            title="Automotive Regulator Initiates Probe into Unintended Acceleration Complaints",
            source="Regulatory Wire",
            content=(
                "NHTSA opens preliminary evaluation covering 240,000 late-model electric vehicles."
            ),
            timestamp=now,
        ),
        MarketSignal(
            title="Linear Television Cable Subscriptions Drop 12% in Latest Industry Survey",
            source="Media Metrics",
            content=(
                "Accelerating cord-cutting pressure dampens broadcast upfront advertising revenue."
            ),
            timestamp=now,
        ),
        MarketSignal(
            title="Metropolitan Marathon Scheduled for Downtown Core Road Closures",
            source="City Wire",
            content="Annual road race will close major transit arteries this coming Sunday.",
            timestamp=now,
        ),
    ]


def fetch_live_signals(limit: int = 10, timeout: float = 3.0) -> list[MarketSignal]:
    """Fetches real-time market signals from Yahoo Finance and SEC EDGAR.

    Falls back gracefully to curated offline signals if ``feedparser`` is unavailable
    or external feeds fail.
    """
    if limit <= 0:
        return []

    signals: list[MarketSignal] = []

    if feedparser is None:
        logger.warning("feedparser is not installed; using curated offline fallback signals.")
        return _fallback_signals()[:limit]

    for url, label in (
        (YAHOO_FINANCE_RSS, "Yahoo Finance"),
        (SEC_EDGAR_8K_URL, "SEC EDGAR 8-K"),
    ):
        if len(signals) >= limit:
            break
        try:
            resp = requests.get(url, headers=REQUEST_HEADERS, timeout=timeout)
            if resp.status_code == 200:
                parsed = feedparser.parse(resp.content)
                remaining = limit - len(signals)
                signals.extend(parse_feed_entries(parsed.entries, label)[:remaining])
            else:
                logger.warning("RSS feed %s returned HTTP %s", label, resp.status_code)
        except requests.RequestException as exc:
            logger.warning("RSS fetch failed for %s: %s", label, exc)

    if not signals:
        signals = _fallback_signals()

    return signals[:limit]
