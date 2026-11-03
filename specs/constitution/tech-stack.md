# Constitution: Technical Architecture & Stack Specification

**Project**: Real-Time Financial Signal & Compliance Screener  
**Directory Scoping**: `Projects/financial-signal-screener/`  
**Methodology**: Spec-Driven Development (SDD)  
**Status**: Approved Baseline  

---

## 1. System Design & Architectural Layers

```
┌────────────────────────────────────────────────────────────────────────┐
│                        INGESTION LAYER                                 │
│      CLI Scenario Replay                FastAPI Webhook Listener       │
│      (data/scenarios.json)              (POST /api/v1/signal)          │
└──────────────────────────────────┬─────────────────────────────────────┘
                                   │
                                   ▼
┌────────────────────────────────────────────────────────────────────────┐
│                        COGNITIVE ROUTER                                │
│       Cerebras gpt-oss-120b (Structured Schema: MarketSignalClassify)  │
│       Execution Path: ignore | quick_update | fact_refresh | full_rev  │
└───────────────────┬────────────────────────────────┬───────────────────┘
                    │ ignore                         │ active path
                    ▼                                ▼
       ┌──────────────────────┐         ┌───────────────────────────────┐
       │ Early Exit Audit Log │         │  STATE & MEMORY LAYER (SQLite)│
       │ (Halt Pipeline)      │         │  SELECT FROM company_memory   │
       └──────────────────────┘         └───────────────┬───────────────┘
                                                        │
                                                        ▼
                                        ┌───────────────────────────────┐
                                        │ FACT EXTRACTION AGENT         │
                                        │ Extract key facts & metrics   │
                                        └───────────────┬───────────────┘
                                                        │
                         ┌──────────────────────────────┴───────────────┐
                         │                                              │
                         │ fact_refresh / full_review                   │ quick_update
                         ▼                                              │
        ┌────────────────────────────────┐                              │
        │ THESIS DELTA COMPARISON AGENT  │                              │
        │ Alignments vs. Contradictions  │                              │
        └────────────────┬───────────────┘                              │
                         │                                              │
                         └──────────────────────┬───────────────────────┘
                                                │
                                                ▼
                               ┌─────────────────────────────────┐
                               │ AUDITED DECISION SYNTHESIS      │
                               │ Action, Risk, Horizon, Rationale│
                               └────────────────┬────────────────┘
                                                │
                                                ▼
┌────────────────────────────────────────────────────────────────────────┐
│                        DISPATCH & SINK LAYER                           │
│   1. Terminal Rich Card   2. SQLite Audit Log   3. Webhook POST Alert  │
└────────────────────────────────────────────────────────────────────────┘
```

---

## 2. Configuration & Environment Variables

All settings load from `.env` in the project or root folder:

| Variable | Type | Default | Description |
|---|---|---|---|
| `CEREBRAS_API_KEY` | `str` | *(Required)* | Authentication token for Cerebras Cloud SDK. |
| `CEREBRAS_MODEL` | `str` | `gpt-oss-120b` | Model name deployed on Cerebras WSE cluster. |
| `SQLITE_DB_PATH` | `str` | `data/company_memory.sqlite` | Filepath to SQLite state database. |
| `MAX_ROUTER_TOKENS` | `int` | `150` | Hard token budget for the classification pass. |
| `MAX_ANALYSIS_TOKENS` | `int` | `600` | Hard token budget for deep thesis evaluation. |
| `WEBHOOK_ALERT_URL` | `str` | `""` | Optional external HTTP endpoint for alert broadcasts. |
| `PORT` | `int` | `8000` | Port for the FastAPI webhook server. |
| `CIRCUIT_TIMEOUT_SEC` | `float` | `2.5` | Max wall-clock seconds before triggering degraded state. |

---

## 3. Processing Pipelines & Routing Algorithm

### 3.1 Step-by-Step Execution Algorithm
1. **Signal Ingestion**: Accept `MarketSignal(title, source, content, timestamp)`.
2. **Router Evaluation**: Send user prompt to Cerebras with `schema_model=MarketSignalClassification`. Hard budget: 150 tokens.
   - If `relevance == "ignore"` OR `target_company == "other"`:
     - Record early exit in `signal_audit_log` with status `ignored`.
     - Return `SignalWorkflowResult(action="ignore", step_count=1)`.
3. **Database Memory Retrieval**:
   - Query `company_memory.sqlite` for `target_company`.
   - Retrieve latest row: `previous_decision`, `last_reviewed_at`, and historical facts list.
4. **Fact Extraction**:
   - Call Cerebras with `schema_model=MarketSignalFacts`.
   - Extract structured metrics (revenue %, recall volumes, regulatory sanctions, management changes).
5. **Conditional Delta Comparison**:
   - If `processing_path` in `["fact_refresh", "full_review"]`:
     - Call Cerebras with `schema_model=MarketSignalComparison`.
     - Compute contradiction flags and stance consistency.
   - Else if `processing_path == "quick_update"`:
     - Skip comparison pass; reuse existing stance as consistent.
6. **Decision Update**:
   - Call Cerebras with `schema_model=MarketSignalDecision`.
   - Output structured buy/sell/watch verdict, risk rating, and horizon.
7. **Multi-Sink Dispatch**:
   - Save decision to SQLite (`signal_audit_log` and updated `company_memory`).
   - Print Rich terminal visual card.
   - If `WEBHOOK_ALERT_URL` is set, fire asynchronous POST webhook.

---

## 4. Components & Concurrency Model

### 4.1 Synchronous Execution Model
- The pipeline intentionally executes **synchronously** inside the calling process.
- Avoids message broker overhead (Redis/RabbitMQ/Celery).
- Each completion call uses `_cerebras_request_with_retry` with exponential backoff (1s, 2s, 4s, capped at 4 attempts) on HTTP 429 rate limits.
- Total pipeline timeout is strictly bound by `CIRCUIT_TIMEOUT_SEC` (default 2.5s).

---

## 5. LLM Prompt Design & Strict Schemas

### 5.1 Classifier System Prompt
```text
You are a senior hedge fund signal intake router.
Your job is to read an incoming financial headline and content, map it to one of the tracked companies:
['chipmaker', 'automotive_company', 'media_company', 'other'],
and select the appropriate processing path:
- 'ignore': Signal is irrelevant, gossip, or about an untracked company.
- 'quick_update': Relevant and confirmatory news that reinforces current investment thesis.
- 'fact_refresh': Relevant update adding neutral facts without challenging thesis.
- 'full_review': Major adverse or disruptive event (regulatory investigation, product recall, margin collapse, activist campaign) that could overturn thesis.
Be extremely selective. Route noise to 'ignore' immediately.
```

### 5.2 Fact Extractor System Prompt
```text
You are an equity research fact extractor.
Analyze the provided market signal. Extract only concrete, verified facts and quantitative metrics.
Do not editorialize or speculate. Output strict JSON matching MarketSignalFacts.
```

### 5.3 Comparison Agent System Prompt
```text
You are a portfolio risk officer.
Compare the newly extracted facts against the prior company memory and historical analyst decision.
Identify any contradictions, unexpected divergences, or confirmations.
Determine if the prior stance is consistent, weakened, or contradicted.
```

### 5.4 Decision Maker System Prompt
```text
You are the Chief Investment Officer.
Synthesize the signal, historical database context, fresh facts, and delta comparison.
Issue an updated, actionable investment recommendation (buy, sell, watch, or ignore) with risk rating and time horizon.
Keep summary concise, authoritative, and direct.
```

---

## 6. Data Layer & SQLite Schema

### 6.1 `company_memory` Table
```sql
CREATE TABLE IF NOT EXISTS company_memory (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_alias TEXT NOT NULL,
    activity_timestamp TEXT NOT NULL,
    activity_type TEXT NOT NULL,
    fact TEXT NOT NULL,
    previous_decision TEXT NOT NULL,
    analyst_note TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_company_alias ON company_memory(company_alias);
```

### 6.2 `signal_audit_log` Table
```sql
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
```

### 6.3 Baseline Seed Data
Seed database with pre-configured coverage for:
- `chipmaker`: Stance `buy`, active thesis on AI accelerator architecture dominance and datacenter margins.
- `automotive_company`: Stance `watch`, active thesis on EV margin contraction and autonomous software delays.
- `media_company`: Stance `sell`, active thesis on cord-cutting ad-revenue decline and high debt service.
