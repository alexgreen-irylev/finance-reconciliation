# Development Plan

An incremental, agent-ready plan to build the Financial Reconciliation Platform MVP in thin, verifiable slices.

## Progress Log (Append-Only)

> **Maintenance note for agents:** Do not rewrite earlier entries or the header. When a phase or milestone finishes, **append** a new dated entry (`YYYY-MM-DD`) with the commit hash and short bullets below.

### 2026-12-27 — `d6ac4cc` (Docs, Architecture & Contracts)
- Reorganized `docs/` numbering and updated `docs/README.md`.
- Added `docs/03-architecture/system-design.md` and `ADR-001`–`ADR-006` (all `Accepted`).
- Added `docs/04-schemas/` (`kafka-events.md`, `database-schemas.md`, `database-data-model.md`, `rest-api.md`) and `docs/05-delivery/development-plan.md`.

### 2026-12-28 — `5c0128f` (Local PostgreSQL & Topology)
- Created 5 databases on local PostgreSQL 19.0 (`intake_db`, `reconciliation_db`, `discrepancy_db`, `reporting_db`, `audit_db`), owned by non-superuser role `frp_dev`.
- Added SQL init scripts in `infra/postgres/init/01`–`06`.
- Added root `AGENTS.md`, `.env` (gitignored), and SSH alias `frp-vm` (`192.168.56.50`).

### 2026-12-30 — `76b94c4` (Phase 0 & Phase 1)
- Scaffolded `uv` monorepo workspace (`pyproject.toml`, `.python-version`, `uv.lock`, `.env.example`), service skeletons, `infra/docker-compose.yml` (Kafka KRaft + UI), and `infra/scripts/setup-vm-docker.sh`.
- Expanded `AGENTS.md` with non-negotiable engineering rules.
- Implemented `libs/platform_common` (envelope, validators, inbox/outbox, Kafka producer/consumer/DLT wrappers, observability, unit tests).

### 2026-12-30 — `(uncommitted)` (Phase 2: Record Intake + Reconciliation)
- Implemented `services/record-intake` (`domain/validation.py` with Moscow period derivation & canonical SHA-256 hash, `infrastructure/` SQLAlchemy Core tables & repository, `application/processor.py` single-transaction inbox+state+outbox processor, FastAPI lifespan + health/metrics) with 18 unit & real-Postgres integration tests.
- Implemented `services/reconciliation` (pure `domain/evaluator.py`, `DeadlineWorker`, `ReconciliationService`, DLT + `failed_work` recovery, JWT/RBAC `POST /api/v1/reconciliation/retries/{failed_work_id}`, `OutboxPublisher` in `main.py`) with 11 unit & real-Postgres integration tests.
- Added and verified `tests/e2e/smoke_slice1.py` end-to-end against live Kafka (`192.168.56.50:9092`) and PostgreSQL 19 (`SMOKE_OK`).
- Ran independent `code-reviewer` audit and fixed all 3 High/Medium findings (`OutboxPublisher` wired in `reconciliation/main.py`, `DltPublisher(producer)` in `smoke_slice1.py`, `clear_correlation_id()` in `finally` in `reconciliation/api/routes.py`).

---

## Delivery Strategy: Slice First, Then Parallelize

```mermaid
flowchart LR
    P0[Phase 0<br/>Skeleton & Infra] --> P1[Phase 1<br/>platform_common]
    P1 --> P2[Phase 2<br/>Intake + Recon<br/>Sequential]
    P2 --> P3[Phase 3<br/>Discrepancy / Reporting / Audit<br/>Parallel via /swarm]
    P3 --> P4[Phase 4<br/>Nginx Gateway + Web UI]
    P4 --> P5[Phase 5<br/>E2E Tests & Hardening]
```

- **Phases 0–2:** Build **sequentially** (single agent or **Orchestrator**) to establish proven patterns.
- **Phase 3:** Once Slice 1 passes end-to-end, use **`/swarm`** to build `Discrepancy`, `Reporting`, and `Audit` in parallel against the locked schemas in `docs/04-schemas/`.

---

## Phase 0 — Project Guardrails, Skeleton & Local Kafka

**Goal:** Every agent shares the same rules, workspace layout, and running infrastructure.

1. Create root **`AGENTS.md`** summarizing non-negotiable invariants:
   - Python 3.13 via `uv`, FastAPI, Pydantic v2, SQLAlchemy 2.0 (async) + `psycopg` v3, Alembic, `aiokafka`.
   - Amounts: `decimal.Decimal` in Python, `NUMERIC(18, 2)` in Postgres, decimal strings in JSON — **never `float`**.
   - Timestamps: timezone-aware `datetime` / `TIMESTAMPTZ` only; periods derived in `Europe/Moscow` (`ADR-004`).
   - Strict DB-per-service isolation; **never** put domain models or DB tables in `libs/platform_common` (`ADR-005`).
   - All changes must match `docs/04-schemas/`.
2. Initialize **`uv` monorepo workspace** (`pyproject.toml`):
   ```text
   libs/platform_common/
   services/record-intake/
   services/reconciliation/
   services/discrepancy/
   services/reporting/
   services/audit/
   services/web-ui/
   infra/
     docker-compose.yml
     nginx/
     postgres/init/
   tests/e2e/
   ```
3. Add **`.env.example`** (DB URLs using `frp_dev`, Kafka bootstrap server, JWT secret placeholder, demo users) and update `.gitignore` (`.env`, `.venv/`, `__pycache__/`, etc.).
4. Create **`infra/docker-compose.yml`** for local messaging:
   - `apache/kafka` in KRaft mode (single broker, `replication-factor = 1`, `partitions = 3`).
   - Topic-init job creating all 7 topics from `docs/04-schemas/kafka-events.md` (`source-payment-records`, `record-intake-outcomes`, `accepted-source-records`, `reconciliation-results`, `discrepancy-events`, `processing-events`, `accepted-source-records.dlt`).
   - Visual Kafka UI (Kafbat UI or Redpanda Console) for inspecting messages, keys, and consumer lag.
5. **Confirm tables exist** in all 5 local Postgres databases (via `infra/postgres/init/02`–`06` or Alembic initial revisions).

**Done when:** `uv sync` succeeds, `docker compose -f infra/docker-compose.yml up -d` starts Kafka + UI with all 7 topics created, and `ruff` + `mypy` + `pytest` run cleanly on the empty workspace.

---

## Phase 1 — Shared Technical Library (`libs/platform_common`)

**Goal:** Reusable infrastructure plumbing with zero domain logic (`ADR-005`).

1. **Event Envelope & Validators:** Pydantic v2 base envelope (`event_id`, `event_type`, `schema_version`, `event_time`, `correlation_id`, `producer`, `business_key`, `payload`), strict `Decimal` amount type (positive, ≤ 2 decimal places), timezone-aware `datetime` type.
2. **Database Helpers:** Async SQLAlchemy engine/session factory, `inbox_events` insert (`ON CONFLICT DO NOTHING`), `outbox_events` insert, and background **Outbox Publisher** using `SELECT ... FOR UPDATE SKIP LOCKED`.
3. **Kafka Wrappers:** `aiokafka` producer wrapper and consumer loop with `enable_auto_commit=False` (commit offset **only after** DB transaction commits), retry with backoff, and DLT publishing helper (`x-dlt-*` headers per `kafka-events.md`).
4. **Observability & Probes:** `structlog` JSON logger binding `correlation_id` (no secrets), Prometheus `/metrics` endpoint, and `/health/live` + `/health/ready` routers.

**Done when:** Unit tests pass for envelope validation, `Decimal`/timezone rejection rules, and outbox/DLT helpers.

---

## Phase 2 — Vertical Slice 1: Core Pipeline (Intake + Reconciliation)

**Goal:** Send a real PPS/OMS payment record into Kafka and watch it flow cleanly through Intake and Reconciliation into PostgreSQL and back to Kafka.

### 2A. Record Intake Service (`services/record-intake`)
1. Internal layers: `domain/`, `application/`, `infrastructure/`, `api/`.
2. Validation + `Europe/Moscow` `reconciliation_period` derivation (`ADR-004`) + canonical payload SHA-256 hash (`FR-001`–`FR-005`).
3. Atomic insert into `accepted_source_records` (`ON CONFLICT DO NOTHING`):
   - New record → save `intake_outcomes` (`ACCEPTED`) + outbox `record-intake-outcomes` + outbox `accepted-source-records`.
   - Same identity + same hash → `REDELIVERED_IDENTICAL` (no `accepted-source-records` event).
   - Same identity + different hash → `REJECTED_CONFLICT`.
   - Invalid / unsupported source → `REJECTED_INVALID` / `REJECTED_UNSUPPORTED_SOURCE`.
4. Unit tests (TDD) + integration test against real Postgres & Kafka.

### 2B. Reconciliation Service (`services/reconciliation`)
1. **Pure domain evaluator (TDD first, zero I/O):** rule evaluation order `DUPLICATE` → `MATCHED` / `AMOUNT_MISMATCH` → `WAITING` / `MISSING`, deadline calculation (`period + 2 days 00:00:00+03:00`), human-readable `explanation`, comparison object (`FR-006`–`FR-014`).
2. Transactional consumer for `accepted-source-records`: updates `payment_groups` (incrementing `result_version`), appends `reconciliation_result_history`, emits `reconciliation-results` with evidence snapshot (`ADR-002`).
3. Scheduled **deadline worker** using `FOR UPDATE SKIP LOCKED` on `idx_payment_groups_waiting_deadline` (`NFR-PERF-003`).
4. Exhausted failure handler writing `failed_work` + `accepted-source-records.dlt` + `processing-events` (`ADR-001`).
5. Authorized retry API: `POST /api/v1/reconciliation/retries/{failed_work_id}` (`OPERATOR` role, atomic status transition `FAILED_ELIGIBLE` → `RETRY_IN_PROGRESS` → `COMPLETED` per `UC-009`).
6. Unit tests for every `Acceptance Matrix` scenario + restart/redelivery integration test.

**Done when:** A smoke-test script publishes sample PPS/OMS messages to `source-payment-records` and produces verified `MATCHED`, `AMOUNT_MISMATCH`, `DUPLICATE`, `WAITING` → `MISSING`, and late-arrival recalculations in `reconciliation_db` and `reconciliation-results`.

---

## Phase 3 — Parallel Build: Remaining Services *(Ideal for `/swarm`)*

Once Phase 2 is merged and contracts are verified, spawn three independent workers in isolated workspaces:

1. **Worker A — `services/discrepancy`:**
   - Consumes `reconciliation-results`; opens/updates/reopens/marks historical (`is_active = false` on `MATCHED`).
   - Exposes `GET /api/v1/discrepancies/{id}`, `POST .../investigations`, `POST .../resolutions` with `expected_version` / `If-Match` optimistic locking (`ADR-003`) and `Idempotency-Key` (`http_idempotency_keys`).
2. **Worker B — `services/reporting`:**
   - Consumes all 5 topics using order-independent, version-guarded upserts into `group_projections`, `group_timeline_events`, and `failed_work_views` (`ADR-002`).
   - Exposes `GET /api/v1/periods/{period}/statistics`, `GET /api/v1/reconciliation-results`, `GET /api/v1/reconciliation-results/{period}/{ref}`, `GET /api/v1/failed-work` (`rest-api.md`).
3. **Worker C — `services/audit`:**
   - Consumes all 5 topics; append-only `INSERT ... ON CONFLICT (event_id) DO NOTHING` into `audit_events` (`event_time` ordering).
   - Operational health/metrics probes.

**Done when:** Each service passes its unit + integration tests and a cross-service replay/out-of-order test succeeds.

---

## Phase 4 — API Gateway, Auth & Web UI

1. **Nginx API Gateway** (`infra/nginx/`): single origin (`http://localhost:8080`) routing per `docs/04-schemas/rest-api.md` + propagating `X-Correlation-ID`.
2. **Demo Auth (`FR-019`):** JWT (Bearer + `frp_session` HTTP-only cookie) with pre-seeded `specialist.anna` (`SPECIALIST`) and `operator.ivan` (`SPECIALIST`, `OPERATOR`).
3. **Web UI (`services/web-ui` — FastAPI + Jinja2 + HTMX):**
   - Login page.
   - Period dashboard (statistics + filtered results table).
   - Detail/explanation view (evidence comparison, timeline, audit trace).
   - Discrepancy investigation & resolution form (handles `409` reload cleanly).
   - Operator failed-work & retry view.

**Done when:** All specialist and operator journeys (`UC-007`–`UC-009`) work end-to-end in a real browser.

---

## Phase 5 — End-to-End Verification & Hardening

1. **Acceptance test suite (`tests/e2e/`):** Covers every row of the Use Cases Acceptance Matrix + auth denials + retry concurrency.
2. **Workload & query-plan check:** Generate load toward `NFR-PERF-001`–`004` (100 rec/s burst, deadline worker latency, list/stats latency) and run `EXPLAIN` checks via `my-postgres` MCP.
3. **Reviews:** Run `code-reviewer` and `security-auditor` subagents before final merge/tag.
4. **README at repo root:** Exact quick-start commands (`NFR-PORT-001`).

---

## Ready-to-Paste Prompt for the Next Agent (Start Phase 0 + Phase 1)

> Read `docs/03-architecture/system-design.md`, `docs/03-architecture/decisions/ADR-005-mvp-local-topology-and-shared-library.md`, `docs/03-architecture/decisions/ADR-006-technology-stack.md`, `docs/04-schemas/`, and `docs/05-delivery/development-plan.md`.
>
> Execute **Phase 0** and **Phase 1** of the development plan only:
> 1. Create root `AGENTS.md` with the project's non-negotiable engineering rules.
> 2. Scaffold the `uv` workspace (`pyproject.toml`, service/lib directories, `.env.example`, updated `.gitignore`).
> 3. Create `infra/docker-compose.yml` for single-node Apache Kafka (KRaft), topic initialization (all 7 topics, 3 partitions), and a Kafka UI.
> 4. Implement `libs/platform_common` (strictly technical plumbing — no domain models) with unit tests covering envelope validation, `Decimal`/timezone rules, and outbox/DLT helpers.
> 5. Verify with `uv run pytest`, `ruff`, and `mypy`, and stop with a clear summary before starting Phase 2.
