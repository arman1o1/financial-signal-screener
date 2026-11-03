# Spec-Driven Development (SDD) Guide

**Project**: Real-Time Financial Signal & Compliance Screener  
**Location**: `Projects/financial-signal-screener/specs/`  

---

## 1. Operational Policies

### Rule 1: Branch Isolation
Every feature, migration, or refactoring task must be developed within its own dedicated git branch (e.g., `feature/cognitive-router`, `feature/fastapi-webhook`). Do not commit incomplete features directly to `main`.

### Rule 2: Context Hygiene
Before starting a new feature cycle or major milestone:
- Run `/compact` to clear ephemeral chat history, or open a fresh agent conversation window.
- Read `specs/constitution/mission.md`, `specs/constitution/tech-stack.md`, and the relevant feature spec to re-anchor the model context without hallucination.

### Rule 3: Validation & Rigorous Review
- Verify implementation against the **Validation Scorecard** defined in each feature spec.
- Check latency watermarks on real Cerebras endpoints:
  - Router classification: $\le$ 120 ms
  - End-to-end multi-tool workflow: $\le$ 1,500 ms
  - Zero Pydantic `ValidationError` exceptions.
- Run `/code-review` and `/security-review` before finalizing pull requests.

### Rule 4: Living Documentation
- Specifications are living documents, not static archives.
- Whenever an API endpoint signature changes, database columns are modified, or execution paths are adjusted, immediately update the corresponding section in `specs/constitution/` and log the change in `CHANGELOG.md`.

---

## 2. Specification Directory Layout

```
Projects/financial-signal-screener/specs/
├── readme.md                       # This SDD operational guide
├── constitution/
│   ├── mission.md                  # Problem, capabilities, domain model, SLA metrics
│   ├── tech-stack.md               # Layers, algorithms, prompts, SQLite schema
│   └── roadmap.md                  # Development milestones and feature backlog
└── templates/
    └── feature-spec-template.md    # Template for authoring feature specs
```
