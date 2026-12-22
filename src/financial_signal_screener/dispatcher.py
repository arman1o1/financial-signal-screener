"""Multi-sink dispatcher delivering audited evaluation results to:

1. Rich terminal visual decision cards
2. Persistent SQLite compliance audit log (handled in pipeline)
3. External Webhook HTTP POST receivers with SSRF protection
"""

from __future__ import annotations

import ipaddress
import logging
import os
import socket
from typing import Any
from urllib.parse import urlparse, urlunparse

import requests
from requests.adapters import HTTPAdapter
from rich.console import Console, Group
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from financial_signal_screener.models import SignalWorkflowResult

logger = logging.getLogger(__name__)
console = Console()

ACTION_COLORS: dict[str, str] = {
    "buy": "bold green",
    "sell": "bold red",
    "watch": "bold yellow",
    "ignore": "dim",
}

RISK_COLORS: dict[str, str] = {
    "low": "green",
    "medium": "yellow",
    "high": "red",
    "critical": "bold red on white",
}

BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "metadata",
        "metadata.google.internal",
        "metadata.goog",
    }
)
_NAT64_PREFIX = ipaddress.IPv6Network("64:ff9b::/96")


def _is_public_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Returns True only for globally routable, non-multicast, non-embedded-private IPs."""
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return _is_public_ip(ip.ipv4_mapped)
        if ip in _NAT64_PREFIX:
            embedded = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
            return _is_public_ip(embedded)
    return ip.is_global and not ip.is_multicast


class _PinnedIPAdapter(HTTPAdapter):
    """Connects directly to a pre-validated IP while preserving TLS SNI and cert validation."""

    def __init__(self, original_hostname: str, is_https: bool, **kwargs: Any) -> None:
        self._original_hostname = original_hostname
        self._is_https = is_https
        super().__init__(**kwargs)

    def init_poolmanager(
        self,
        connections: int,
        maxsize: int,
        block: bool = False,
        **pool_kwargs: Any,
    ) -> None:
        if self._is_https:
            pool_kwargs["assert_hostname"] = self._original_hostname
            pool_kwargs["server_hostname"] = self._original_hostname
        super().init_poolmanager(connections, maxsize, block=block, **pool_kwargs)


def _validate_and_resolve_webhook(
    url: str,
    *,
    allow_private: bool = False,
) -> tuple[str, str, int, list[str], bool] | None:
    """Validates a webhook URL and returns ``(pinned_url, host_header, port, ips, is_https)``."""
    if "\\" in url:
        return None

    parsed = urlparse(url)
    if parsed.scheme not in {"https", "http"} or not parsed.netloc or not parsed.hostname:
        return None

    try:
        explicit_port = parsed.port
    except ValueError:
        return None

    is_https = parsed.scheme == "https"
    default_port = 443 if is_https else 80
    port = explicit_port if explicit_port is not None else default_port
    hostname = parsed.hostname.lower().rstrip(".")

    if hostname in BLOCKED_HOSTNAMES and not allow_private:
        return None

    # Check literal IP addresses first without DNS lookup
    try:
        literal_ip = ipaddress.ip_address(hostname)
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        if not allow_private and not _is_public_ip(literal_ip):
            return None
        resolved_ips = [str(literal_ip)]
    elif allow_private:
        resolved_ips = []
    else:
        try:
            addr_infos = socket.getaddrinfo(hostname, port)
        except socket.gaierror:
            logger.warning("Webhook DNS resolution failed for host: %s", hostname)
            return None

        if not addr_infos:
            return None

        resolved_ips = []
        for info in addr_infos:
            raw_ip = str(info[4][0]).split("%", 1)[0]
            try:
                ip_obj = ipaddress.ip_address(raw_ip)
            except ValueError:
                return None
            if not _is_public_ip(ip_obj):
                return None
            resolved_ips.append(str(ip_obj))

    host_display = f"[{hostname}]" if ":" in hostname else hostname
    host_header = (
        f"{host_display}:{port}"
        if explicit_port is not None and port != default_port
        else host_display
    )
    if resolved_ips:
        pinned_ip = resolved_ips[0]
        pinned_host = f"[{pinned_ip}]" if ":" in pinned_ip else pinned_ip
        pinned_netloc = f"{pinned_host}:{port}" if explicit_port is not None else pinned_host
        pinned_url = urlunparse(parsed._replace(netloc=pinned_netloc))
    else:
        pinned_url = url

    return pinned_url, host_header, port, resolved_ips, is_https


def is_safe_webhook_url(url: str, *, allow_private: bool = False) -> bool:
    """Validates that a webhook URL uses HTTP(S) and does not target internal/metadata hosts."""
    return _validate_and_resolve_webhook(url, allow_private=allow_private) is not None


def render_decision_card(
    result: SignalWorkflowResult,
    verbose: bool = False,
    target_console: Console | None = None,
) -> None:
    """Renders an audited visual decision card in the terminal using Rich."""
    active_console = target_console or console
    action_style = ACTION_COLORS.get(result.decision_action.lower(), "white")
    risk_style = RISK_COLORS.get(result.risk_level.lower(), "white")

    grid = Table.grid(expand=True, padding=(0, 1))
    grid.add_column(ratio=2)
    grid.add_column(ratio=3)

    safe_company = escape(result.target_company)
    safe_title = escape(result.title)
    safe_summary = escape(result.summary)
    safe_steps = " -> ".join(escape(step) for step in result.steps_executed)

    grid.add_row(
        f"[bold]Target Entity:[/] {safe_company}",
        (
            f"[bold]Action:[/] [{action_style}]{escape(result.decision_action.upper())}[/]  |  "
            f"[bold]Risk:[/] [{risk_style}]{escape(result.risk_level.upper())}[/]"
        ),
    )
    grid.add_row(
        f"[bold]Execution Path:[/] [cyan]{escape(result.processing_path)}[/]",
        (
            f"[bold]Confidence:[/] {result.confidence * 100:.1f}%  |  "
            f"[bold]Horizon:[/] {escape(result.time_horizon)}"
        ),
    )
    grid.add_row(
        f"[bold]Latency:[/] [magenta]{result.telemetry.total_duration_ms:.1f} ms[/]",
        (
            f"[bold]Throughput:[/] [cyan]{result.telemetry.tokens_per_second:,.1f} tok/s[/] "
            f"({escape(result.telemetry.provider)})"
        ),
    )

    content_lines = [
        f"[bold underline]Headline:[/] {safe_title}",
        f"[bold]Executive Summary:[/] {safe_summary}",
        f"[bold]Steps Executed ({len(result.steps_executed)}):[/] [dim]{safe_steps}[/]",
    ]
    if verbose:
        content_lines.append(
            f"[dim]Signal ID: {escape(result.signal_id)} | "
            f"Tokens Generated: {result.telemetry.completion_tokens} | "
            f"Provider Latency: {result.telemetry.latency_ms:.1f} ms[/]"
        )

    body = Group(grid, Text(""), Text.from_markup("\n".join(content_lines)))

    panel = Panel(
        body,
        title=f"[{action_style}]SIGNAL EVALUATION: {escape(result.target_company.upper())}[/]",
        subtitle=(
            f"[dim]SLA Budget: <1500ms | Actual: {result.telemetry.total_duration_ms:.1f}ms[/]"
        ),
        border_style="cyan" if result.decision_action != "ignore" else "dim",
        expand=False,
    )

    active_console.print(panel)


def dispatch_webhook(
    result: SignalWorkflowResult,
    webhook_url: str | None = None,
    *,
    allow_private: bool = False,
    timeout: float = 2.0,
) -> bool:
    """Dispatches result payload via HTTP POST to an external webhook receiver."""
    url = webhook_url or os.getenv("WEBHOOK_ALERT_URL")
    if not url:
        return False

    resolved = _validate_and_resolve_webhook(url, allow_private=allow_private)
    if resolved is None:
        logger.warning("Blocked unsafe or non-public webhook URL: %s", url)
        return False

    pinned_url, host_header, _port, resolved_ips, is_https = resolved
    original_hostname = (urlparse(url).hostname or "").lower().rstrip(".")

    try:
        payload = result.model_dump()
        with requests.Session() as session:
            session.trust_env = False
            if resolved_ips and original_hostname:
                session.mount(
                    "https://" if is_https else "http://",
                    _PinnedIPAdapter(original_hostname=original_hostname, is_https=is_https),
                )
            response = session.post(
                pinned_url,
                json=payload,
                headers={"Host": host_header},
                timeout=timeout,
                allow_redirects=False,
            )
        return response.status_code in {200, 201, 202, 204}
    except (requests.RequestException, ValueError) as exc:
        logger.warning("Webhook dispatch failed for %s: %s", url, exc)
        return False


def dispatch_result(
    result: SignalWorkflowResult,
    webhook_url: str | None = None,
    verbose: bool = False,
    render_terminal: bool = True,
    allow_private_webhook: bool = False,
    target_console: Console | None = None,
) -> dict[str, Any]:
    """Coordinates dispatching across terminal and outbound webhook sinks."""
    if render_terminal:
        render_decision_card(result, verbose=verbose, target_console=target_console)

    webhook_sent = dispatch_webhook(
        result,
        webhook_url=webhook_url,
        allow_private=allow_private_webhook,
    )

    return {
        "signal_id": result.signal_id,
        "terminal_rendered": render_terminal,
        "webhook_dispatched": webhook_sent,
    }
