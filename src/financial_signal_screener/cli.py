"""Command-Line Interface for the Real-Time Financial Signal & Compliance Screener.

Runs local scenario replays, live RSS streams, and benchmarks SLA latency watermarks.
"""

from __future__ import annotations

import argparse
import json
import time
from collections.abc import Sequence
from pathlib import Path

from pydantic import ValidationError
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from financial_signal_screener.db import DEFAULT_DATA_DIR, DEFAULT_DB_PATH, init_db
from financial_signal_screener.dispatcher import dispatch_result
from financial_signal_screener.ingest_rss import fetch_live_signals
from financial_signal_screener.models import MarketSignal, SignalWorkflowResult
from financial_signal_screener.pipeline import run_signal_pipeline

console = Console()
err_console = Console(stderr=True)


def build_parser() -> argparse.ArgumentParser:
    """Builds the CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="signal-screener",
        description="Real-Time Financial Signal & Compliance Screener CLI",
    )
    parser.add_argument(
        "--replay",
        type=str,
        default=str(DEFAULT_DATA_DIR / "scenarios.json"),
        help="Path to JSON file with pre-calibrated scenario signals for replay",
    )
    parser.add_argument(
        "--live-rss",
        action="store_true",
        help="Poll live SEC EDGAR and Yahoo Finance RSS feeds instead of replay",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=10,
        help="Maximum number of live RSS signals to evaluate (default: 10)",
    )
    parser.add_argument(
        "--filter-ticker",
        type=str,
        choices=["chipmaker", "automotive_company", "media_company", "other"],
        help="Filter displayed/summarized signals by company alias",
    )
    parser.add_argument(
        "--db",
        type=str,
        default=str(DEFAULT_DB_PATH),
        help="SQLite database path",
    )
    parser.add_argument(
        "--no-save",
        action="store_true",
        help="Evaluate signals without persisting decisions or audit logs to SQLite",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Emit results as machine-readable JSON instead of Rich terminal cards",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Print verbose telemetry, token counts, and step traces",
    )
    return parser


def parse_arguments(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parses CLI arguments."""
    return build_parser().parse_args(argv)


def load_replay_scenarios(
    file_path: str | Path,
    target_console: Console | None = None,
) -> list[MarketSignal]:
    """Loads a list of validated signals from a JSON benchmark file."""
    active_console = target_console or err_console
    path = Path(file_path)
    if not path.is_file():
        active_console.print(f"[bold red]Scenario file not found:[/] {file_path}")
        return []

    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        active_console.print(f"[bold red]Failed to read scenario file:[/] {exc}")
        return []

    if not isinstance(data, list):
        active_console.print("[bold red]Scenario file must contain a JSON array of signals.[/]")
        return []

    signals: list[MarketSignal] = []
    for idx, item in enumerate(data):
        if not isinstance(item, dict):
            active_console.print(
                f"[bold red]Invalid scenario entry at index {idx}: expected JSON object.[/]"
            )
            return []
        try:
            signals.append(MarketSignal.model_validate(item))
        except ValidationError as exc:
            active_console.print(f"[bold red]Invalid scenario entry at index {idx}:[/] {exc}")
            return []
    return signals


def render_summary_table(
    results: Sequence[SignalWorkflowResult],
    total_wall_time_s: float,
    target_console: Console | None = None,
) -> None:
    """Renders a Rich summary table with latency and SLA compliance metrics."""
    active_console = target_console or console
    table = Table(title="Execution Summary & SLA Compliance Scorecard", expand=True)
    table.add_column("Metric", style="bold cyan")
    table.add_column("Value", style="bold white")
    table.add_column("SLA Threshold", style="dim")
    table.add_column("Status", style="bold")

    total = len(results)
    if total == 0:
        active_console.print("[yellow]No signals were evaluated.[/]")
        return

    ignored = sum(1 for r in results if r.processing_path == "ignore")
    active = total - ignored
    durations = [r.telemetry.total_duration_ms for r in results]
    avg_latency = sum(durations) / total
    max_latency = max(durations)
    sla_violations = sum(1 for d in durations if d > 1500.0)
    avg_tps = sum(r.telemetry.tokens_per_second for r in results) / total

    table.add_row("Total Signals Evaluated", str(total), "-", "[green]OK[/]")
    table.add_row("Cognitively Pruned (Ignored)", str(ignored), "-", "[dim]Filtered[/]")
    table.add_row("Deeply Evaluated", str(active), "-", "[cyan]Processed[/]")
    table.add_row(
        "Mean Latency",
        f"{avg_latency:.1f} ms",
        "<= 1,500 ms",
        "[green]PASS[/]" if avg_latency <= 1500 else "[red]FAIL[/]",
    )
    table.add_row(
        "Max Peak Latency",
        f"{max_latency:.1f} ms",
        "<= 1,500 ms",
        "[green]PASS[/]" if max_latency <= 1500 else "[yellow]ATTN[/]",
    )
    table.add_row(
        "SLA Violations (>1.5s)",
        str(sla_violations),
        "0",
        "[green]PASS[/]" if sla_violations == 0 else "[red]FAIL[/]",
    )
    table.add_row(
        "Average Throughput",
        f"{avg_tps:,.1f} tok/s",
        ">= 1,000 tok/s",
        "[green]PASS[/]" if avg_tps >= 1000 else "[yellow]OK[/]",
    )
    table.add_row("Total Batch Time", f"{total_wall_time_s:.2f} s", "-", "[dim]Complete[/]")

    active_console.print(table)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point returning a POSIX exit code."""
    args = parse_arguments(argv)

    if not args.json_output:
        console.print(
            Panel(
                f"[bold cyan]Real-Time Financial Signal & Compliance Screener[/]\n"
                f"Database: [dim]{args.db}[/] | "
                f"Mode: [bold]{'Live RSS' if args.live_rss else 'Scenario Replay'}[/]",
                border_style="cyan",
            )
        )

    if args.live_rss:
        if not args.json_output:
            console.print("[dim]Fetching live headlines from SEC EDGAR and Yahoo RSS...[/]")
        signals = fetch_live_signals(limit=args.limit)
    else:
        replay_path = Path(args.replay)
        signals = load_replay_scenarios(replay_path)
        if not signals and not replay_path.is_file():
            return 1

    if not signals:
        if args.json_output:
            print("[]")
        else:
            console.print("[yellow]No signals found to evaluate. Exiting.[/]")
        return 0

    if not args.no_save:
        init_db(args.db)

    results: list[SignalWorkflowResult] = []
    batch_start = time.perf_counter()

    for sig in signals:
        result = run_signal_pipeline(sig, db_path=args.db, save_to_db=not args.no_save)
        if args.filter_ticker and result.target_company != args.filter_ticker:
            continue

        results.append(result)
        if not args.json_output:
            dispatch_result(result, verbose=args.verbose)

    total_batch_time = time.perf_counter() - batch_start

    if args.json_output:
        print(json.dumps([r.model_dump() for r in results], indent=2))
    else:
        console.print("")
        render_summary_table(results, total_batch_time)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
