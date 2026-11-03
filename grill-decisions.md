# Grill Decisions: Real-Time Financial Signal & Compliance Screener

**Project**: `Projects/financial-signal-screener/`  
**Date**: 2026-11-03  
**Status**: All blocking decisions resolved  

---

## 1. Decision Table

| # | Decision | Depends on | Status | Choice | Why / Trade-offs |
|---|---|---|---|---|---|
| 1 | **Core LLM Backend** | — | `resolved` | Cerebras Cloud SDK (`gpt-oss-120b`) | Needed for 1,500+ TPS sub-second synchronous reasoning without queues. |
| 2 | **Structured Output Engine** | #1 | `resolved` | Pydantic v2 + strict JSON schema | Guarantees zero schema validation errors in downstream tools. |
| 3 | **State & Thesis Persistence** | — | `resolved` | SQLite (`company_memory.sqlite`) | Fast, zero-infrastructure ACID storage for historical analyst decisions. |
| 4 | **Implementation Language** | — | `resolved` | Python 3.10+ | Matches Cerebras SDK and existing course dependencies. |
| 5 | **Primary Interface & Consumption** | #1, #3 | `resolved` | Dual CLI runner + FastAPI webhook server | Enables quick interactive terminal testing and real-time webhook ingestion. |
| 6 | **Data Ingestion & Feed Strategy** | #5 | `resolved` | Hybrid: Synthetic replay dataset + live SEC/Yahoo RSS | Deterministic local benchmarking plus optional live feed streaming. |
| 7 | **Alert & Output Sink** | #5 | `resolved` | Multi-sink: Rich terminal cards + SQLite log + Webhook POST | Supports terminal view, historical compliance audits, and webhook alerts. |
| 8 | **Fallback & Latency Guardrails** | #1 | `resolved` | Exponential backoff retry + circuit-breaker timeout | Keeps pipeline fast, resilient to rate limits, and avoids hung requests. |
| 9 | **Testing & Evaluation Suite** | #2, #6 | `resolved` | Multi-tier: Pytest unit tests (mocked) + Golden Scenario benchmark (live SLA) | Covers both offline CI and live performance SLA verification (<1.5s total, <100ms routing). |

---

## 2. Shared Understanding

- **What's Being Built**: A high-speed financial signal surveillance and analyst thesis updating engine that processes streaming corporate events in real-time.
- **Target User**: Quantitative researchers, equity research analysts, and compliance officers needing instant synthesis without waiting for asynchronous queue batches.
- **Core Processing Architecture**:
  1. *Router*: Sub-100ms classification filtering signal relevance and selecting execution paths (`ignore`, `quick_update`, `fact_refresh`, `full_review`).
  2. *Memory Service*: Local SQLite database (`company_memory.sqlite`) tracking historical holdings, previous stances (`buy`, `sell`, `watch`), and analyst notes.
  3. *Deep Analysis Chain*: Fact extraction, delta thesis comparison, and compliance risk scoring.
  4. *Multi-Sink Delivery*: Live Rich terminal cards, persistent SQLite audit trails, and outbound webhook POST notifications.
- **Interfaces**: Dual-entrypoint system featuring a CLI runner (`screener.py`) for benchmarking/local replay and a FastAPI server (`server.py`) for live webhook ingestion.
- **Explicitly Out of Scope**: Automated live brokerage order execution, distributed Kafka clusters, and complex web frontend UI frameworks.

---

## 3. Assumptions

- Cerebras API key (`CEREBRAS_API_KEY`) is active and has quota for `gpt-oss-120b`.
- Ingestion RSS feeds (SEC EDGAR / Yahoo) are public and do not require paid subscription proxies.
- Single-instance SQLite database with WAL mode is sufficient for local and webhook read/write throughput.

---

## 4. Top Risks & Mitigations

1. **Risk: Cerebras API 429 Rate Limits on Bursty Feeds**  
   *Mitigation*: Implement exponential backoff with jitter and a client-side token bucket rate-limiter before the router stage.
2. **Risk: False-Positive Signal Pruning (Router Drops High-Impact News)**  
   *Mitigation*: Calibrate the routing system prompt with high sensitivity for regulatory/legal keywords and run regression tests against the Golden Scenario suite.
3. **Risk: Network Flakiness on External RSS Sources**  
   *Mitigation*: Hybrid architecture falls back to cached/synthetic local replay datasets if live external RSS queries timeout.
