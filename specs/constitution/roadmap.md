# Constitution: Project Roadmap & Backlog

**Project**: Real-Time Financial Signal & Compliance Screener  
**Directory Scoping**: `Projects/financial-signal-screener/`  
**Methodology**: Spec-Driven Development (SDD)  
**Status**: Active  

---

## 1. Development Phases

```
┌────────────────────────────────────────────────────────────────────────┐
│                        DEVELOPMENT ROADMAP                             │
├─────────────────────┬──────────────────────┬───────────────────────────┤
│ Phase 1: Core Engine│ Phase 2: Services    │ Phase 3: Live Feeds & CI  │
│ (Milestones M1–M3)  │ (Milestones M4–M5)   │ (Milestones M6–M7)        │
└─────────────────────┴──────────────────────┴───────────────────────────┘
```

### Phase 1: Core Architecture & Synchronous Pipeline (M1 – M3)
- **M1**: Data models & strict Pydantic schemas (`MarketSignal`, `MarketSignalClassification`, `MarketSignalFacts`, `MarketSignalComparison`, `MarketSignalDecision`).
- **M2**: SQLite memory service, seed migration, and audit log tables.
- **M3**: Cognitive router, fact extractor, and delta decision pipeline with Cerebras Cloud SDK.

### Phase 2: Interfaces & Multi-Sink Delivery (M4 – M5)
- **M4**: Interactive CLI runner with `rich` decision card rendering and latency telemetry.
- **M5**: FastAPI webhook server (`/api/v1/signal`) with outbound HTTP webhook broadcaster.

### Phase 3: Live Ingestion & Benchmark Suite (M6 – M7)
- **M6**: SEC EDGAR & Yahoo Finance RSS live ingestion module with synthetic fallback.
- **M7**: Golden scenario test harness & latency SLA validation suite (<1.5s total SLA).

---

## 2. Features Backlog

### Phase 1 Backlog
- [ ] Implement `models.py` with strict Pydantic v2 schemas (`extra="forbid"`).
- [ ] Implement `db.py` managing SQLite connection, WAL mode, queries, and seed data.
- [ ] Implement `router.py` with 4-way selective routing and early exit logic.
- [ ] Implement `pipeline.py` sequencing Router → Memory → Extraction → Comparison → Decision.

### Phase 2 Backlog
- [ ] Implement `cli.py` (`signal-screener`) with `--replay`, `--filter-ticker`, and `--verbose` flags.
- [ ] Implement `server.py` FastAPI service with `/api/v1/signal` endpoint and health checks.
- [ ] Implement `dispatcher.py` managing multi-sink alerting (Terminal, DB audit, Webhook).

### Phase 3 Backlog
- [ ] Implement `ingest_rss.py` parsing live SEC EDGAR 8-K and Yahoo Finance RSS feeds.
- [ ] Create `data/scenarios.json` containing 10 calibrated golden scenarios across all 4 routing paths.
- [ ] Create `tests/test_pipeline.py` testing mocked unit logic and live SLA benchmark timings.
