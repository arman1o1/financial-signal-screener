# Real-Time Financial Signal & Compliance Screener

[![CI](https://github.com/arman1o1/financial-signal-screener/actions/workflows/ci.yml/badge.svg)](https://github.com/arman1o1/financial-signal-screener/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

A low-latency market surveillance and thesis-updating engine powered by Cerebras structured inference (`gpt-oss-120b`). The system processes unstructured financial news, regulatory filings, and corporate press releases in real time, routing signals into dynamic cognitive execution paths and updating investment stances within a sub-second to 1.5s SLA.

Conventional LLM surveillance pipelines rely on asynchronous message brokers, background workers, and polling loops that introduce 15 to 45 second delays. By pairing Cerebras' high-throughput structured decoding with selective path routing and SQLite WAL memory, this engine executes signal triage, relational memory lookup, fact extraction, and delta thesis comparison within a single synchronous request lifecycle.

## Architecture Overview

```mermaid
flowchart TD
    In["Incoming Financial Signal"] --> Router{"Cognitive Router (<100ms)"}
    Router -->|"Path: ignore"| EarlyExit["Audit Log & Early Exit"]
    Router -->|"Path: quick_update"| Memory["Load SQLite Memory"]
    Router -->|"Path: fact_refresh"| Memory
    Router -->|"Path: full_review"| Memory
    Memory --> Extract["Extract Fresh Facts & Metrics"]
    Extract -->|"quick_update"| Decision["Synthesize Decision Update"]
    Extract -->|"fact_refresh / full_review"| Compare["Compare Delta vs Prior Thesis"]
    Compare --> Decision
    Decision --> Sinks["Multi-Sink Dispatch: Rich Terminal, SQLite Audit, Webhook"]
```

The engine classifies each incoming signal into one of four execution paths:

- **`ignore`**: Irrelevant noise or untracked companies short-circuit immediately after triage.
- **`quick_update`**: Confirmatory news reinforcing the current thesis executes fact extraction and decision synthesis, skipping delta comparison.
- **`fact_refresh`**: Incremental operational updates trigger a delta comparison against prior analyst notes.
- **`full_review`**: Material disruptions (regulatory probes, recalls, margin collapse) trigger full thesis re-evaluation.

## Project Structure

```text
.
├── .github/workflows/ci.yml               # Ruff, mypy, and pytest CI across Python 3.10–3.12
├── src/financial_signal_screener/
│   ├── __init__.py                        # Public package exports and version
│   ├── cli.py                             # `signal-screener` CLI (replay, live RSS, JSON, SLA scorecard)
│   ├── client.py                          # Cerebras SDK wrapper, backoff retries, and deterministic simulator
│   ├── db.py                              # Context-managed SQLite storage (WAL mode, busy timeout, seeds)
│   ├── dispatcher.py                      # Multi-sink dispatcher (Rich cards, SSRF-hardened webhooks)
│   ├── ingest_rss.py                      # Live RSS ingestion (SEC EDGAR 8-K, Yahoo Finance, HTML cleanup)
│   ├── models.py                          # Strict Pydantic v2 data contracts (extra="forbid")
│   ├── pipeline.py                        # Synchronous multi-stage cognitive workflow orchestrator
│   ├── router.py                          # Sub-100ms cognitive triage router
│   ├── server.py                          # FastAPI webhook/REST service with `create_app` factory
│   └── py.typed                           # PEP 561 typing marker
├── data/
│   └── scenarios.json                     # Calibrated benchmark suite spanning all 4 routing paths
├── specs/                                 # Spec-Driven Development constitution, architecture, and roadmap
├── tests/                                 # Offline CPU-runnable pytest suite
├── pyproject.toml                         # Hatchling packaging, CLI scripts, Ruff, mypy, and pytest config
├── LICENSE                                # MIT License
└── README.md
```

## Setup

### Prerequisites

- Python 3.10 or higher
- Cerebras Cloud API key (optional for offline evaluation; a deterministic simulator activates automatically when `CEREBRAS_API_KEY` is unset)

### Installation

```bash
git clone https://github.com/arman1o1/financial-signal-screener.git
cd financial-signal-screener

# Using uv (recommended)
uv venv
uv pip install -e ".[dev]"

# Or standard venv + pip
python -m venv .venv
source .venv/bin/activate      # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

Configure environment variables (optional for offline simulator mode):

```bash
cp .env.example .env
```

Set `CEREBRAS_API_KEY` and `CEREBRAS_MODEL` (default `gpt-oss-120b`) in `.env` for live Cerebras inference.

## Usage

### 1. Command-Line Interface (`signal-screener`)

Replay the calibrated benchmark suite and print an SLA compliance scorecard:

```bash
signal-screener --replay data/scenarios.json
```

Filter results to a specific tracked company (`chipmaker`, `automotive_company`, `media_company`):

```bash
signal-screener --replay data/scenarios.json --filter-ticker chipmaker --verbose
```

Emit machine-readable JSON without mutating the SQLite database:

```bash
signal-screener --replay data/scenarios.json --no-save --json
```

Poll live SEC EDGAR 8-K and Yahoo Finance RSS feeds (falls back cleanly to curated signals if offline):

```bash
signal-screener --live-rss --limit 5
```

### 2. FastAPI Webhook & REST Service

Start the API server:

```bash
uvicorn financial_signal_screener.server:app --host 0.0.0.0 --port 8000 --reload
```

#### Endpoints

- **`POST /api/v1/signal`**: Submit a market signal for synchronous evaluation.
  ```bash
  curl -X POST http://localhost:8000/api/v1/signal \
    -H "Content-Type: application/json" \
    -d '{
      "title": "NVIDIA Blackwell Ultra GPU orders accelerate across all tier-1 cloud providers",
      "source": "TechWire",
      "content": "Datacenter rack allocations sold out through Q3 next year."
    }'
  ```
- **`GET /api/v1/companies/{alias}`**: Retrieve active thesis and historical fact memory for a covered company (`chipmaker`, `automotive_company`, `media_company`).
- **`GET /api/v1/audit?limit=10`**: Inspect immutable compliance audit logs.
- **`GET /healthz`**: Service health status, active model name, and database mode.

## Testing & Quality Checks

All checks run offline on CPU with zero external API keys required:

```bash
ruff check src tests
ruff format --check src tests
mypy src
pytest tests/ -v
```

## License

MIT – see [LICENSE](LICENSE).
