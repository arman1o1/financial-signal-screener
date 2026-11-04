"""
Multi-sink dispatcher delivering audited evaluation results to:
1. Rich terminal visual decision cards
2. Persistent SQLite compliance audit log
3. External Webhook HTTP POST receivers
"""

import os
from typing import Any
from urllib.parse import urlparse
import requests
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from models import SignalWorkflowResult

console = Console()

ACTION_COLORS = {
    "buy": "bold green",
    "sell": "bold red",
    "watch": "bold yellow",
    "ignore": "dim",
}

RISK_COLORS = {
    "low": "green",
    "medium": "yellow",
    "high": "red",
    "critical": "bold red on white",
}


def render_decision_card(result: SignalWorkflowResult, verbose: bool = False) -> None:
    """Renders an audited visual decision card in the terminal using Rich."""
    action_style = ACTION_COLORS.get(result.decision_action.lower(), "white")
    risk_style = RISK_COLORS.get(result.risk_level.lower(), "white")

    grid = Table.grid(expand=True)
    grid.add_column(ratio=2)
    grid.add_column(ratio=3)

    grid.add_row(
        f"[bold]Target Entity:[/] {result.target_company}",
        f"[bold]Action:[/] [{action_style}]{result.decision_action.upper()}[/]  |  [bold]Risk:[/] [{risk_style}]{result.risk_level.upper()}[/]"
    )
    grid.add_row(
        f"[bold]Execution Path:[/] [cyan]{result.processing_path}[/]",
        f"[bold]Confidence:[/] {result.confidence * 100:.1f}%  |  [bold]Horizon:[/] {result.time_horizon}"
    )
    grid.add_row(
        f"[bold]Latency:[/] [magenta]{result.telemetry.total_duration_ms:.1f} ms[/]",
        f"[bold]Throughput:[/] [cyan]{result.telemetry.tokens_per_second:,.1f} tok/s[/] ({result.telemetry.provider})"
    )

    content_str = (
        f"[bold underline]Headline:[/] {result.title}\n\n"
        f"[bold]Executive Summary:[/] {result.summary}\n\n"
        f"[bold]Steps Executed ({len(result.steps_executed)}):[/] [dim]{' -> '.join(result.steps_executed)}[/]"
    )

    if verbose:
        content_str += f"\n[dim]Signal ID: {result.signal_id} | Tokens Generated: {result.telemetry.completion_tokens}[/]"

    panel = Panel(
        content_str,
        title=f"[{action_style}]SIGNAL EVALUATION: {result.target_company.upper()}[/]",
        subtitle=f"[dim]SLA Budget: <1500ms | Actual: {result.telemetry.total_duration_ms:.1f}ms[/]",
        border_style="cyan" if result.decision_action != "ignore" else "dim",
        expand=False,
    )

    console.print(panel)


def dispatch_webhook(result: SignalWorkflowResult, webhook_url: str | None = None) -> bool:
    """Dispatches result payload via HTTP POST to an external webhook receiver."""
    url = webhook_url or os.getenv("WEBHOOK_ALERT_URL")
    if not url:
        return False

    parsed = urlparse(url)
    # SSRF guard: Require standard HTTP/HTTPS schemes and block cloud metadata IP
    if parsed.scheme not in ["https", "http"] or not parsed.netloc:
        console.print(f"[yellow]Warning: Insecure or invalid webhook URL: {url}[/]")
        return False

    if parsed.hostname in ["169.254.169.254", "metadata.google.internal"]:
        console.print("[red]Security Error: Attempted dispatch to cloud metadata service blocked.[/]")
        return False

    try:
        payload = result.model_dump()
        response = requests.post(url, json=payload, timeout=2.0)
        return response.status_code in [200, 201, 202, 204]
    except Exception as exc:
        console.print(f"[yellow]Warning: Webhook dispatch failed: {exc}[/]")
        return False


def dispatch_result(
    result: SignalWorkflowResult,
    webhook_url: str | None = None,
    verbose: bool = False,
    render_terminal: bool = True
) -> dict[str, Any]:
    """Coordinates dispatching across terminal, database (handled in pipeline), and webhook."""
    if render_terminal:
        render_decision_card(result, verbose=verbose)

    webhook_sent = dispatch_webhook(result, webhook_url=webhook_url)

    return {
        "signal_id": result.signal_id,
        "terminal_rendered": render_terminal,
        "webhook_dispatched": webhook_sent,
    }
