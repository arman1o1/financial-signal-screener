"""
SQLite persistent storage and state management for historical analyst decisions,
company baseline memory, and audited signal processing trails.
"""

from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from typing import Any

from models import CompanyMemoryContext, MarketSignalDecision, SignalWorkflowResult

DEFAULT_DATA_DIR = Path(__file__).parent / "data"
DEFAULT_DB_PATH = DEFAULT_DATA_DIR / "company_memory.sqlite"


def get_connection(db_path: Path | str = DEFAULT_DB_PATH, read_only: bool = False) -> sqlite3.Connection:
    """Creates an SQLite connection with WAL mode and row dictionary support."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    if read_only and path.exists():
        uri = f"file:{path.resolve().as_posix()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True)
    else:
        conn = sqlite3.connect(str(path))
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")

    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Path | str = DEFAULT_DB_PATH) -> None:
    """Initializes tables and indexes for company memory and audit logs."""
    conn = get_connection(db_path)
    with conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS company_memory (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                company_alias TEXT NOT NULL,
                activity_timestamp TEXT NOT NULL,
                activity_type TEXT NOT NULL,
                fact TEXT NOT NULL,
                previous_decision TEXT NOT NULL,
                analyst_note TEXT NOT NULL
            );
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_company_alias ON company_memory(company_alias);
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS signal_audit_log (
                signal_id TEXT PRIMARY KEY,
                timestamp TEXT NOT NULL,
                title TEXT NOT NULL,
                source TEXT NOT NULL,
                target_company TEXT NOT NULL,
                processing_path TEXT NOT NULL,
                decision_action TEXT NOT NULL,
                risk_level TEXT NOT NULL,
                confidence REAL NOT NULL,
                steps_count INTEGER NOT NULL,
                total_time_ms REAL NOT NULL,
                tokens_per_second REAL NOT NULL,
                raw_summary TEXT NOT NULL
            );
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_audit_timestamp ON signal_audit_log(timestamp DESC);
        """)
    conn.close()
    seed_default_companies(db_path)


def seed_default_companies(db_path: Path | str = DEFAULT_DB_PATH) -> None:
    """Populates baseline analyst memory for the three tracked companies if empty."""
    conn = get_connection(db_path)
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) as cnt FROM company_memory")
    count = cursor.fetchone()["cnt"]

    if count > 0:
        conn.close()
        return

    now = datetime.now(timezone.utc).isoformat()
    seeds = [
        # Chipmaker
        ("chipmaker", now, "earnings_call", "Next-gen GPU architecture demonstrates 3x energy efficiency improvement.", "buy", "Dominant market share (>80%) in AI datacenter accelerators with strong margin moats."),
        ("chipmaker", now, "supply_chain", "Hyperscaler forward purchase commitments extended through Q4.", "buy", "Dominant market share (>80%) in AI datacenter accelerators with strong margin moats."),
        ("chipmaker", now, "margin_analysis", "Datacenter gross margins remain resilient at 74%.", "buy", "Dominant market share (>80%) in AI datacenter accelerators with strong margin moats."),
        ("chipmaker", now, "packaging", "Lead times for advanced packaging contracted from 40 to 22 weeks.", "buy", "Dominant market share (>80%) in AI datacenter accelerators with strong margin moats."),
        ("chipmaker", now, "risk_assessment", "Customer concentration elevated: top 4 cloud providers represent 48% of revenue.", "buy", "Dominant market share (>80%) in AI datacenter accelerators with strong margin moats."),

        # Automotive Company
        ("automotive_company", now, "pricing_strategy", "Average selling price declined 6% year-over-year in primary export markets.", "watch", "Price competition compressing gross margins; autonomous FSD regulatory approval delayed."),
        ("automotive_company", now, "raw_materials", "Battery raw material costs softened by 14%, partially offsetting price cuts.", "watch", "Price competition compressing gross margins; autonomous FSD regulatory approval delayed."),
        ("automotive_company", now, "software_adoption", "Autonomous software subscription attach rate hovered below 12%.", "watch", "Price competition compressing gross margins; autonomous FSD regulatory approval delayed."),
        ("automotive_company", now, "product_roadmap", "Next-gen mass market platform timeline pushed to late next year.", "watch", "Price competition compressing gross margins; autonomous FSD regulatory approval delayed."),
        ("automotive_company", now, "regulatory_filing", "Delivery volumes in Europe faced tariffs and elevated port congestion.", "watch", "Price competition compressing gross margins; autonomous FSD regulatory approval delayed."),

        # Media Company
        ("media_company", now, "advertising_revenue", "Linear television advertising revenue fell 11% in the latest quarter.", "sell", "Traditional cable subscriber runoff accelerating; streaming profitability targets uncertain."),
        ("media_company", now, "subscriber_metrics", "Direct-to-consumer streaming churn increased to 5.4% following price hikes.", "sell", "Traditional cable subscriber runoff accelerating; streaming profitability targets uncertain."),
        ("media_company", now, "rights_commitments", "Long-term sports broadcasting contractual rights obligations total $18B over 5 years.", "sell", "Traditional cable subscriber runoff accelerating; streaming profitability targets uncertain."),
        ("media_company", now, "debt_structure", "Debt service ratio tightened following recent corporate refinancing.", "sell", "Traditional cable subscriber runoff accelerating; streaming profitability targets uncertain."),
        ("media_company", now, "box_office", "Studio theatrical release slate underperformed historical box office averages.", "sell", "Traditional cable subscriber runoff accelerating; streaming profitability targets uncertain."),
    ]

    with conn:
        conn.executemany("""
            INSERT INTO company_memory (
                company_alias, activity_timestamp, activity_type, fact, previous_decision, analyst_note
            ) VALUES (?, ?, ?, ?, ?, ?)
        """, seeds)
    conn.close()


def load_company_memory(db_path: Path | str, target_company: str, limit: int = 5) -> CompanyMemoryContext:
    """Retrieves previous decision and historical facts for a given company."""
    if target_company == "other":
        return CompanyMemoryContext(
            found_in_db=False,
            target_company="other",
            previous_decision="none",
            last_reviewed_at=None,
            facts=[],
            analyst_note="Untracked entity"
        )

    conn = get_connection(db_path, read_only=True)
    cursor = conn.cursor()
    cursor.execute("""
        SELECT company_alias, activity_timestamp, activity_type, fact, previous_decision, analyst_note
        FROM company_memory
        WHERE company_alias = ?
        ORDER BY id DESC
        LIMIT ?
    """, (target_company, limit))
    rows = cursor.fetchall()
    conn.close()

    if not rows:
        return CompanyMemoryContext(
            found_in_db=False,
            target_company=target_company,
            previous_decision="none",
            last_reviewed_at=None,
            facts=[],
            analyst_note="No prior history recorded"
        )

    return CompanyMemoryContext(
        found_in_db=True,
        target_company=target_company,
        previous_decision=rows[0]["previous_decision"],
        last_reviewed_at=rows[0]["activity_timestamp"],
        facts=[r["fact"] for r in rows],
        analyst_note=rows[0]["analyst_note"]
    )


def save_company_decision(
    db_path: Path | str,
    target_company: str,
    decision: MarketSignalDecision,
    fact: str = "",
    activity_type: str = "signal_evaluation"
) -> None:
    """Appends an updated decision and fact into the company memory history."""
    if target_company == "other":
        return

    conn = get_connection(db_path)
    now = datetime.now(timezone.utc).isoformat()
    with conn:
        conn.execute("""
            INSERT INTO company_memory (
                company_alias, activity_timestamp, activity_type, fact, previous_decision, analyst_note
            ) VALUES (?, ?, ?, ?, ?, ?)
        """, (target_company, now, activity_type, fact or decision.summary, decision.action, decision.summary))
    conn.close()


def log_signal_audit(db_path: Path | str, result: SignalWorkflowResult, source: str = "Newswire") -> None:
    """Inserts a structured processing audit record into signal_audit_log."""
    conn = get_connection(db_path)
    now = datetime.now(timezone.utc).isoformat()
    with conn:
        conn.execute("""
            INSERT OR REPLACE INTO signal_audit_log (
                signal_id, timestamp, title, source, target_company, processing_path,
                decision_action, risk_level, confidence, steps_count, total_time_ms,
                tokens_per_second, raw_summary
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            result.signal_id,
            now,
            result.title,
            source,
            result.target_company,
            result.processing_path,
            result.decision_action,
            result.risk_level,
            result.confidence,
            len(result.steps_executed),
            result.telemetry.total_duration_ms,
            result.telemetry.tokens_per_second,
            result.summary
        ))
    conn.close()


def get_audit_logs(db_path: Path | str = DEFAULT_DB_PATH, limit: int = 20) -> list[dict[str, Any]]:
    """Fetches recent audit records for compliance inspection."""
    conn = get_connection(db_path, read_only=True)
    cursor = conn.cursor()
    cursor.execute("""
        SELECT signal_id, timestamp, title, source, target_company, processing_path,
               decision_action, risk_level, confidence, steps_count, total_time_ms,
               tokens_per_second, raw_summary
        FROM signal_audit_log
        ORDER BY timestamp DESC
        LIMIT ?
    """, (limit,))
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return rows
