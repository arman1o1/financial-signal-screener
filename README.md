# Real-Time Financial Signal & Compliance Screener

A low-latency market surveillance and thesis updating engine powered by Cerebras ultra-fast inference (`gpt-oss-120b`). The system processes unstructured financial news, regulatory filings, and corporate press releases in real time, routing signals into dynamic cognitive execution paths and updating investment stances in sub-second latency.

Conventional LLM surveillance pipelines rely on asynchronous message brokers, background workers, and polling loops that introduce 15 to 45 second delays. By leveraging Cerebras' 1,500+ tokens-per-second generation velocity, this engine executes signal triage, relational memory lookup, fact extraction, and delta thesis comparison within a single synchronous request lifecycle (<1.5s SLA).

---

## Architecture Overview

```mermaid
flowchart TD
    In[Incoming Financial Signal] --> Router{Cognitive Router <100ms}
    Router -->|Path: ignore| EarlyExit[Audit Log & Early Exit]
    Router -->|Path: quick_update| Memory[Load SQLite Memory]
    Router -->|Path: fact_refresh| Memory
    Router -->|Path: full_review| Memory
    Memory --> Extract[Extract Fresh Facts & Metrics]
    Extract -->|quick_update| Decision[Synthesize Decision Update]
    Extract -->|fact_refresh / full_review| Compare[Compare Delta vs Prior Thesis]
    Compare --> Decision
    Decision --> Sinks[Multi-Sink Dispatch: Rich Terminal, SQLite Audit, Webhook]
```

The engine classifies each incoming signal into one of four execution paths:
- **`ignore`**: Irrelevant noise or untracked companies short-circuit immediately in <45ms.
- **`quick_update`**: Confirmatory news reinforcing current thesis executes fact extraction and decision synthesis, skipping comparison.
- **`fact_refresh`**: Relevant updates adding new operational data trigger a delta comparison against prior analyst notes.
- **`full_review`**: Material disruptions (regulatory probes, recalls, margin collapse) trigger deep thesis re-evaluation.

---

## Project Structure

```
.
├── client.py              # Cerebras SDK wrapper with exponential backoff & deterministic simulator
├── db.py                  # SQLite storage (WAL mode, company memory, audit logging, baseline seeds)
├── dispatcher.py          # Multi-sink dispatcher (Rich terminal cards, SQLite audit, Webhook POST)
├── ingest_rss.py          # Live RSS ingestion for SEC EDGAR 8-K filings and Yahoo Finance
├── models.py              # Strict Pydantic v2 data contracts (extra="forbid")
├── pipeline.py            # Synchronous multi-tool workflow orchestrator
├── screener.py            # Interactive CLI runner with replay mode and SLA compliance scorecards
├── server.py              # FastAPI webhook and REST service
├── data/
│   └── scenarios.json     # Calibrated benchmark test suite spanning all 4 routing paths
├── specs/                 # Spec-Driven Development (SDD) constitution, architecture, and roadmap
├── tests/
│   └── test_pipeline.py   # Pytest unit and latency SLA test suite
├── .env.example           # Example configuration template
├── requirements.txt       # Python dependencies
└── README.md
```

---

## Setup

### Prerequisites
- Python 3.10 or higher
- Cerebras Cloud API key (optional for offline evaluation; deterministic simulator activates automatically if unset)

### Installation

1. Clone the repository and navigate into the project directory:
   ```bash
   git clone <repository-url>
   cd financial-signal-screener
   ```

2. Create and activate a virtual environment:
   ```bash
   python -m venv .venv
   # On Linux/macOS:
   source .venv/bin/activate
   # On Windows:
   .venv\Scripts\activate
   ```

3. Install required dependencies:
   ```bash
   pip install -r requirements.txt
   ```

4. Configure environment variables:
   ```bash
   cp .env.example .env
   ```
   Edit `.env` and set your `CEREBRAS_API_KEY`:
   ```ini
   CEREBRAS_API_KEY=your_cerebras_api_key_here
   CEREBRAS_MODEL=gpt-oss-120b
   ```

---

## Usage

### 1. Command-Line Interface (CLI)

#### Replay Benchmark Scenarios
Evaluate the pre-calibrated scenario suite and generate a terminal SLA compliance scorecard:
```bash
python screener.py --replay data/scenarios.json
```

#### Filter by Covered Company
Restrict processing to a specific entity alias (`chipmaker`, `automotive_company`, `media_company`):
```bash
python screener.py --replay data/scenarios.json --filter-ticker chipmaker
```

#### Stream Live RSS Feeds
Poll recent SEC EDGAR 8-K filings and Yahoo Finance corporate headlines:
```bash
python screener.py --live-rss
```

#### Verbose Telemetry
Display per-step execution paths, token counts, and latency breakdowns:
```bash
python screener.py --replay data/scenarios.json --verbose
```

---

### 2. FastAPI Webhook Service

Start the REST API server:
```bash
uvicorn server:app --host 0.0.0.0 --port 8000 --reload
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

- **`GET /api/v1/companies/{alias}`**: Retrieve active thesis and historical fact memory for a covered company.
  ```bash
  curl http://localhost:8000/api/v1/companies/chipmaker
  ```

- **`GET /api/v1/audit`**: Inspect immutable compliance audit logs.
  ```bash
  curl http://localhost:8000/api/v1/audit?limit=10
  ```

- **`GET /healthz`**: Service health status and connectivity check.
  ```bash
  curl http://localhost:8000/healthz
  ```

---

## Testing

Run the automated test suite with pytest:
```bash
pytest tests/ -v
```

The test suite validates:
- Pydantic strict schema validation and payload length constraints
- SQLite connection pooling, WAL mode, and baseline seed data
- Cognitive router triage accuracy across noise and covered companies
- Sub-100ms early-exit and sub-1,500ms active pipeline SLA compliance
- FastAPI endpoints and outbound webhook SSRF protections
