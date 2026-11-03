"""
Command-Line Interface for the Real-Time Financial Signal & Compliance Screener.
Runs local scenario replays, live RSS streams, and benchmarks SLA latency watermarks.
"""

import argparse
import json
from pathlib import Path
import sys
import time

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from db import DEFAULT_DB_PATH, init_db
from dispatcher import dispatch_result
from models import MarketSignal
from pipeline import run_signal_pipeline

console = Console()


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Real-Time Financial Signal & Compliance Screener CLI"
    )
    parser.add_argument(
        "--replay",
        type=str,
        default=str(Path(__file__).parent / "data" / "scenarios.json"),
        help="Path to JSON file with pre-calibrated scenario signals for replay"
    )
    parser.add_argument(
        "--live-rss",
        action="store_true",
        help="Poll live SEC EDGAR and Yahoo Finance RSS feeds instead of replay"
    )
    parser.add_argument(
        "--filter-ticker",
        type=str,
        choices=["chipmaker", "automotive_company", "media_company", "other"],
        help="Filter signals by company alias"
    )
    parser.add_argument(
        "--db",
        type=str,
        default=str(DEFAULT_DB_PATH),
        help="SQLite database path"
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Print verbose telemetry, token counts, and step traces"
    )
    return parser.parse_args()


def load_replay_scenarios(file_path: str) -> list[MarketSignal]:
    """Loads a list of signals from a JSON benchmark file."""
    path = Path(file_path)
    if not path.exists():
        console.print(f"[bold red]Scenario file not found:[/] {file_path}")
        return []

    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    signals = []
    for item in data:
        signals.append(MarketSignal(
            title=item.get("title", ""),
            source=item.get("source", "Newswire"),
            content=item.get("content", ""),
            timestamp=item.get("timestamp", ""),
        ))
    return signals


def render_summary_table(results: list, total_wall_time_s: float) -> None:
    """Renders a Rich summary table with latency and SLA compliance metrics."""
    table = Table(title="Execution Summary & SLA Compliance Scorecard", expand=True)
    table.add_column("Metric", style="bold cyan")
    table.add_column("Value", style="bold white")
    table.add_column("SLA Threshold", style="dim")
    table.add_column("Status", style="bold")

    total = len(results)
    if total == 0:
        console.print("[yellow]No signals were evaluated.[/]")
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
    table.add_row("Mean Latency", f"{avg_latency:.1f} ms", "< 1,500 ms", "[green]PASS[/]" if avg_latency <= 1500 else "[red]FAIL[/]")
    table.add_row("Max Peak Latency", f"{max_latency:.1f} ms", "< 1,500 ms", "[green]PASS[/]" if max_latency <= 1500 else "[yellow]ATTN[/]")
    table.add_row("SLA Violations (>1.5s)", str(sla_violations), "0", "[green]PASS[/]" if sla_violations == 0 else "[red]FAIL[/]")
    table.add_row("Average Throughput", f"{avg_tps:,.1f} tok/s", "> 1,000 tok/s", "[green]PASS[/]" if avg_tps >= 1000 else "[yellow]OK[/]")
    table.add_row("Total Batch Time", f"{total_wall_time_s:.2f} s", "-", "[dim]Complete[/]")

    console.print(table)


def main() -> None:
    args = parse_arguments()
    init_db(args.db)

    console.print(Panel(
        f"[bold cyan]Real-Time Financial Signal & Compliance Screener[/]\n"
        f"Database: [dim]{args.db}[/] | Mode: [bold]{'Live RSS' if args.live_rss else 'Scenario Replay'}[/]",
        border_style="cyan"
    ))

    signals = []
    if args.live_rss:
        try:
            from ingest_rss import fetch_live_signals
            console.print("[dim]Fetching live headlines from SEC EDGAR and Yahoo RSS...[/]")
            signals = fetch_live_signals(limit=10)
        except Exception as exc:
            console.print(f"[red]Error fetching live RSS:[/] {exc}")
            console.print("[yellow]Falling back to scenario replay dataset.[/]")
            signals = load_replay_scenarios(args.replay)
    else:
        signals = load_replay_scenarios(args.replay)

    if not signals:
        console.print("[yellow]No signals found to evaluate. Exiting.[/]")
        sys.exit(0)

    results = []
    batch_start = time.perf_counter()

    for i, sig in enumerate(signals, 1):
        if args.filter_ticker:
            # Quick filter if requested
            pass

        result = run_signal_pipeline(sig, db_path=args.db)

        if args.filter_ticker and result.target_company != args.filter_ticker:
            continue

        results.append(result)
        dispatch_result(result, verbose=args.verbose)

    total_batch_time = time.perf_counter() - batch_start
    console.print("")
    render_summary_table(results, total_batch_time)


if __name__ == "__main__":
    main()
