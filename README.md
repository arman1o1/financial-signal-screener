# Real-Time Financial Signal & Compliance Screener

> Institutional-grade, sub-second market surveillance and analyst thesis updating engine powered by Cerebras ultra-fast inference, SQLite memory, and strict structured outputs.

---

## 1. Mission Statement

Financial analysts and risk officers are overwhelmed by the volume of real-time market noise—press releases, earnings transcripts, regulatory filings, and social chatter. Conventional GPU-based LLM architectures require asynchronous job queues, background workers, and polling loops that introduce 10–30s delays, rendering LLM evaluation too slow for real-time order desks or compliance alarms.

The **Real-Time Financial Signal & Compliance Screener** uses Cerebras' 1,500+ TPS inference engine to build a synchronous, sub-second cognitive pipeline. It triages incoming market signals in under 100ms, short-circuits untracked noise, loads historical analyst stance and compliance limits from a persistent SQLite database, extracts fresh facts and metrics, and produces audited thesis updates and compliance risk cards in under 1.5 seconds.

---

## 2. Concepts & Techniques Applied

- **Low-Latency Cognitive Routing**: 2-stage filtering pattern (`ignore`, `quick_update`, `fact_refresh`, `full_review`) to minimize compute and avoid redundant tool calls.
- **Strict Structured Outputs**: Strict Pydantic v2 schemas (`extra="forbid"`) coupled with Cerebras JSON Schema enforcement (`response_format={"type": "json_schema", "strict": True}`).
- **Persistent Memory & State Machine**: SQLite relational database tracking company history, prior ratings, analyst rationale, and compliance risk constraints.
- **Synchronous Chained Multi-Tool Execution**: Multi-step pipeline executing entirely within the bounds of a single synchronous HTTP/webhook cycle without background polling.
- **Streaming Telemetry & Benchmarking**: Instrumentation capturing TTFT, end-to-end latency, and throughput across providers.

---

## 3. Architecture & Component Outline

```mermaid
flowchart TD
    A[Incoming Market Signal / Press Release] --> B[Classifier & Router <100ms]
    B -->|Irrelevant / Untracked| C[Terminal State: Ignored / Logged]
    B -->|Tracked & Relevant| D[Load SQLite Company Memory]
    D --> E[Extract Fresh Facts & Metrics]
    E -->|Reinforces Thesis| G[Write Structured Thesis Update]
    E -->|Contradictory / High Impact| F[Delta Comparison vs Prior Thesis]
    F --> G
    G --> H[Audited Compliance Card & Risk Alert <1.5s]
```

### Core Components
1. **Signal Ingestion & Mock Feed Generator**:
   - Webhook endpoint and RSS listener for incoming corporate announcements, SEC filings, and news feeds.
2. **Cognitive Router (`router.py`)**:
   - Single-token/low-budget Cerebras classification classifying target entity, relevance score, and required downstream tools.
3. **Analyst Memory Service (`memory.py`)**:
   - SQLite database (`company_memory.sqlite`) tracking historical decisions (`buy`, `sell`, `watch`), holding limits, and analyst notes.
4. **Analysis & Synthesis Engine (`analyzer.py`)**:
   - Structured Pydantic models for `MarketSignalClassification`, `MarketSignalFacts`, `MarketSignalComparison`, and `MarketSignalDecision`.
5. **Interactive Telemetry Dashboard / Webhook Service (`app.py`)**:
   - Real-time terminal (`rich`) or lightweight web dashboard visualizing processing path, token speed, and investment decision cards.

---

## 4. Setup Prerequisites & Datasets

### Prerequisites
- Python 3.10+
- Dependencies: `cerebras-cloud-sdk`, `pydantic>=2.8.0`, `sqlite3`, `rich`, `python-dotenv`, `fastapi`, `uvicorn`
- `CEREBRAS_API_KEY` configured in `.env`

### Target Datasets & Feeds
- **SEC EDGAR RSS Feed**: Real-time 8-K (current events) and 10-Q filings.
- **Financial News Headlines**: Kaggle Financial PhraseBank or Yahoo Finance RSS.
- **Synthetic Historical Thesis Seed**: Pre-populated SQLite database with institutional coverage on key tickers (semiconductors, automotive, tech, energy).

---

## 5. Stretch Goals

- **Webhook Push Notifications**: Instant Telegram or Slack alert cards with interactive buttons to approve thesis updates.
- **Automated Fallback & Latency Guardrails**: Multi-provider fallback (e.g., Cerebras primary with GPU secondary) benchmarking live TTFT and failover reliability.
- **Multi-Ticker Portfolio Cross-Impact**: Evaluate how a single supplier announcement impacts downstream portfolio holdings simultaneously via concurrent Cerebras calls.
