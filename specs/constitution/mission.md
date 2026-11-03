# Constitution: Mission & System Specification

**Project**: Real-Time Financial Signal & Compliance Screener  
**Directory Scoping**: `Projects/financial-signal-screener/`  
**Methodology**: Spec-Driven Development (SDD)  
**Status**: Approved Baseline  

---

## 1. Overview & Motivation

### 1.1 Problem Statement
Modern institutional investment desks and compliance teams face thousands of unstructured corporate events each day—regulatory filings, press releases, supply chain disruptions, and executive statements. Existing LLM-powered surveillance architectures rely on standard GPU cloud endpoints and asynchronous processing (message queues, background workers, polling loops). This introduces 15–45 second response delays, creating unacceptable lag for real-time market surveillance, order desk alerts, and fast compliance interventions.

### 1.2 Core Capabilities
- **Sub-100ms Signal Triage**: Classify signal relevance, map entity aliases to tracked tickers, and pick the optimal execution path in under 100ms using Cerebras ultra-fast decode.
- **Cognitive Execution Pruning**: Short-circuit noise immediately via an `ignore` branch, avoiding unnecessary database lookups and downstream tool evaluations.
- **Relational Memory Augmentation**: Seamlessly retrieve historical analyst notes, active thesis ratings (`buy`, `sell`, `watch`), and holding limits from a persistent SQLite database (`company_memory.sqlite`).
- **Deep Delta Reasoning**: When mixed or contradictory signals arrive, execute a structured delta comparison between newly extracted facts and the prior analyst baseline.
- **Multi-Sink Compliance Alerting**: Disseminate audited risk ratings, thesis updates, and execution recommendations concurrently via Rich terminal cards, SQLite audit logs, and outbound webhook POST notifications.

### 1.3 User Value
- Eliminates queue-and-poll architectural complexity in favor of synchronous request-reply pipelines.
- Delivers audited corporate risk intelligence in <1.5 seconds end-to-end.
- Guarantees 100% schema-valid JSON outputs via strict Pydantic v2 contracts.

---

## 2. Core Workflow & Lifecycles

### 2.1 Domain Workflow Diagram
```mermaid
flowchart TD
    In([Incoming Signal / News Event]) --> Route{Router Classification<br>&lt;100ms}
    Route -->|Path: ignore| TermIgnored[Log to Audit & Terminate]
    Route -->|Path: quick_update / fact_refresh / full_review| DB[Load Company Memory from SQLite]
    DB --> Ext[Extract Fresh Facts & Metrics]
    Ext --> DecBranch{Processing Path?}
    DecBranch -->|quick_update| Synth[Synthesize Updated Decision]
    DecBranch -->|fact_refresh / full_review| Comp[Compare Fresh Facts vs Prior Thesis]
    Comp --> Synth
    Synth --> WriteDB[Persist Updated Stance to SQLite]
    WriteDB --> Dispatch[Dispatch to Multi-Sink: Terminal, Audit, Webhook]
    Dispatch --> Out([End-to-End Complete &lt;1.5s])
```

### 2.2 Execution Paths & State Transitions

| Processing Path | Trigger Condition | Execution Chain | SLA Target |
|---|---|---|---|
| `ignore` | Signal is irrelevant or entity is untracked (`other`) | Classify → Log Audit → Halt | < 150 ms |
| `quick_update` | Confirmatory positive news reinforcing current thesis | Classify → Load DB → Extract Facts → Write Decision | < 800 ms |
| `fact_refresh` | Neutral update adding new facts without thesis shift | Classify → Load DB → Extract Facts → Compare Delta → Write Decision | < 1,200 ms |
| `full_review` | Material risks (recall, margin collapse, regulatory probe, CFO resignation) | Classify → Load DB → Extract Facts → In-depth Compare → Write Decision | < 1,500 ms |

---

## 3. Interface & API Design

### 3.1 Dual-Interface Architecture

#### Interface A: CLI Runner (`screener.py`)
```bash
python screener.py [OPTIONS]
```
- `--replay <file.json>`: Path to local benchmark dataset for deterministic scenario playback (default: `data/scenarios.json`).
- `--live-rss`: Stream recent corporate announcements from SEC EDGAR / Yahoo RSS feeds.
- `--filter-ticker <alias>`: Restrict processing to specific company alias (e.g., `chipmaker`, `automotive_company`).
- `--verbose`: Render full JSON schemas and raw token-per-second telemetry breakdown.

#### Interface B: FastAPI Webhook Service (`server.py`)
- **Port**: `8000` (configurable via `PORT`)
- **Endpoints**:
  - `POST /api/v1/signal`: Synchronous webhook endpoint accepting raw signal payload, returning structured decision card within 1.5s SLA.
  - `GET /api/v1/companies/{alias}`: Returns current active thesis, historical fact trail, and risk limits.
  - `GET /api/v1/audit`: Returns paginated execution traces, processing paths, and latency watermarks.
  - `GET /healthz`: Health and Cerebras connectivity check.

#### `POST /api/v1/signal` Schema
**Request Body**:
```json
{
  "title": "NVIDIA Unveils Next-Gen AI Accelerator Exceeding Efficiency Targets",
  "source": "PR Newswire",
  "content": "Full text or excerpt of the press release...",
  "timestamp": "2026-11-03T23:00:00Z"
}
```

**Response Body (200 OK)**:
```json
{
  "signal_id": "sig_9823f4b",
  "processing_path": "quick_update",
  "target_company": "chipmaker",
  "action": "buy",
  "confidence": 0.94,
  "risk_level": "low",
  "summary": "Confirms dominant architectural lead in datacenter inference; reinforces buy thesis.",
  "time_horizon": "12_months",
  "steps_executed": ["classify_signal", "load_company_memory", "extract_facts", "update_decision"],
  "telemetry": {
    "total_duration_ms": 782.4,
    "classification_ms": 86.2,
    "tokens_per_second": 1642.5
  }
}
```

---

## 4. System Domain & Entity Model

### 4.1 Strict Pydantic Contracts
1. `MarketSignal`: Raw input signal with title, source, content, and timestamp.
2. `MarketSignalClassification`:
   - `target_company`: Literal[`"chipmaker"`, `"automotive_company"`, `"media_company"`, `"other"`]
   - `relevance`: Literal[`"high"`, `"medium"`, `"low"`, `"ignore"`]
   - `processing_path`: Literal[`"ignore"`, `"quick_update"`, `"fact_refresh"`, `"full_review"`]
   - `confidence`: float (0.0 to 1.0)
   - `recommended_tools`: list[str]
3. `MarketSignalFacts`:
   - `key_facts`: list[str]
   - `metric_changes`: list[str]
   - `signal_sentiment`: Literal[`"positive"`, `"neutral"`, `"negative"`, `"mixed"`]
4. `MarketSignalComparison`:
   - `stance_consistency`: Literal[`"consistent"`, `"weakened"`, `"contradicted"`, `"neutral"`]
   - `aligns_with_prior`: bool
   - `contradictions`: list[str]
   - `thesis_shifts`: list[str]
5. `MarketSignalDecision`:
   - `action`: Literal[`"buy"`, `"sell"`, `"watch"`, `"ignore"`]
   - `summary`: str
   - `risk_level`: Literal[`"low"`, `"medium"`, `"high"`, `"critical"`]
   - `time_horizon`: Literal[`"immediate"`, `"3_months"`, `"12_months"`, `"long_term"`]
   - `confidence`: float

---

## 5. UI Layout & Response Formatting

### 5.1 Rich Terminal Dashboard
For each signal evaluated in CLI mode, render an audited decision panel:
```
┌─ [DECISION] chipmaker ──────────────────────────────────────────────┐
│ Action: BUY  │ Risk: LOW │ Confidence: 94% │ Path: quick_update      │
├─────────────────────────────────────────────────────────────────────┤
│ Headline: NVIDIA Unveils Next-Gen AI Accelerator                    │
│ Prior Thesis: BUY (Maintains 85%+ market share in AI accelerators)   │
│ Delta: New specs exceed power-efficiency targets by 30%.            │
│ Summary: Strong confirmation of margin moat. Reiterate Overweight.  │
├─────────────────────────────────────────────────────────────────────┤
│ Latency: 782ms  │ TPS: 1,642 tok/s │ Steps: 4/4 executed            │
└─────────────────────────────────────────────────────────────────────┘
```

---

## 6. Scope Boundaries

### In Scope (MVP)
- Sub-second pipeline using Cerebras Cloud SDK (`gpt-oss-120b`).
- 4-path cognitive router (`ignore`, `quick_update`, `fact_refresh`, `full_review`).
- SQLite storage for company state and historical signal audit logs.
- Dual CLI runner and FastAPI webhook receiver.
- Golden scenario benchmark suite testing SLA and routing precision.
- Exponential backoff retry with circuit-breaker timeout.

### Deferred (Post-MVP)
- Live trade execution / broker API integration.
- Distributed message bus (Kafka/RabbitMQ).
- Multi-user authentication & RBAC.
- Complex React/Next.js single-page application.

---

## 7. Success Metrics & Verification

| Metric | Target SLA | Verification Method |
|---|---|---|
| Classification Latency | $\le$ 120 ms | Measured via `time.perf_counter()` on router call |
| End-to-End Pipeline Latency | $\le$ 1,500 ms | Measured end-to-end on full review path |
| Schema Validation Accuracy | 100% | Zero `ValidationError` exceptions across benchmark suite |
| Cognitive Pruning Rate | $\ge$ 95% on noise | `ignore` path triggers and halts without DB write |
| Throughput | $\ge$ 1,200 tokens/sec | Monitored across all completion generation passes |
