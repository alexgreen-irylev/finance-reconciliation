# Phase 0–2 Status Report

**Date:** 2026-12-30  
**Scope:** Phases 0, 1, and 2 of `docs/05-delivery/development-plan.md`  
**Overall Status:** Complete — all automated quality gates green (97/97 tests) and live Kafka + PostgreSQL E2E smoke test passed (`SMOKE_OK`).

---

## 1. Delivered Work

### Phase 0 — Guardrails, Workspace & Infrastructure
- Updated root `AGENTS.md` with non-negotiable engineering rules (Python 3.13/`uv`, `Decimal`/timezone rules, DB-per-service isolation, `libs/platform_common` boundary, manual Kafka commits, security).
- Scaffolded the `uv` monorepo workspace (`.python-version`, `pyproject.toml`, `uv.lock`, `.env.example`, updated `.gitignore`) with 6 service packages and `libs/platform_common`.
- Added `infra/docker-compose.yml` (single-node `apache/kafka:3.9.1` in KRaft mode advertising `192.168.56.50:9092`, `kafka-init` for all 7 topics with 3 partitions / RF=1, and `ghcr.io/kafbat/kafka-ui:latest` on port `8085`) and `infra/scripts/setup-vm-docker.sh`.
- Installed Docker `29.1.3` and Docker Compose `2.40.3+ds1-0ubuntu1` on `frp-vm`, started the stack, and verified all 7 topics and Kafbat UI (`HTTP 200`) from Windows.
- Verified all 5 local PostgreSQL 19 databases (`intake_db`, `reconciliation_db`, `discrepancy_db`, `reporting_db`, `audit_db`) and all 20 expected tables exist and are owned by `frp_dev`.

### Phase 1 — Shared Technical Library (`libs/platform_common`)
- Strictly technical plumbing (no domain models or service tables):
  - `types.py`: `PositiveDecimalAmount`, `DecimalAmount`, `AwareDatetime`, `Europe/Moscow` helpers (`tzdata` included).
  - `envelope.py`: generic `EventEnvelope[PayloadT]` (`extra="ignore"`, `UPPER_SNAKE_CASE` `event_type`, Kafka JSON serialization).
  - `db/`: async SQLAlchemy engine/session helpers, `inbox_events` / `outbox_events` Core tables, `try_insert_inbox_event`, `insert_outbox_event`, `OutboxPublisher` (`FOR UPDATE SKIP LOCKED`).
  - `kafka/`: `KafkaProducerWrapper`, `DltMetadata` / `DltPublisher` (8 `x-dlt-*` headers per `kafka-events.md` Section 5.7), `KafkaConsumerRunner` (`enable_auto_commit=False`, exponential backoff, `NonRetryableError`, `on_exhausted` hook).
  - `observability/`: `structlog` JSON logging with `correlation_id` binding and recursive secret redaction, Prometheus `/metrics`, and `/health/live` + `/health/ready` routers.

### Phase 2 — Vertical Slice 1 (Record Intake + Reconciliation)
- **`services/record-intake/`**: `IntakeSettings`, domain models, pure `validation.py` (`Europe/Moscow` period derivation, canonical SHA-256 hash, strict `Decimal`/timezone validation, malformed JSON never dropped), SQLAlchemy Core tables & repository, single-transaction `RecordIntakeProcessor` (inbox + state + outbox), FastAPI app/lifespan, and `main.py` (`WindowsSelectorEventLoopPolicy`).
- **`services/reconciliation/`**: `ReconciliationSettings`, domain models, pure `evaluator.py` (`DUPLICATE` → `MATCHED`/`AMOUNT_MISMATCH` → `WAITING`/`MISSING`, `period + 2 days 00:00:00+03:00` deadline), SQLAlchemy Core tables & repository, `ReconciliationService`, `DeadlineWorker`, DLT + `failed_work` recovery, 3-transaction manual retry state machine, JWT/RBAC `POST /api/v1/reconciliation/retries/{failed_work_id}`, FastAPI app, and `main.py`.
- **`tests/e2e/smoke_slice1.py`**: Cross-service live smoke test covering `MATCHED`, `AMOUNT_MISMATCH`, `DUPLICATE`, `REDELIVERED_IDENTICAL`, `REJECTED_CONFLICT`, `REJECTED_INVALID`, and `WAITING` → `MISSING` → late `MATCHED` (`v3`).

---

## 2. Phase 2 Orchestration Breakdown

| Stage | Role | Mode | Scope / Outcome |
|---|---|---|---|
| **0. Plan** | Planning Model | Sequential | Locked contracts, Windows `SelectorEventLoop` rules, and disjoint file boundaries. |
| **1. Prep** | Execution Orchestrator | Sequential | Updated root + service `pyproject.toml` and ran `uv sync --all-packages` once to avoid `uv.lock`/`.venv` races. |
| **2A. Build** | `Record Intake Engineer` | Parallel (`invoke_subagent`) | Exclusive ownership of `services/record-intake/` (`uv run --no-sync`). Delivered 18 passing tests. |
| **2B. Build** | `Reconciliation Engineer` | Parallel (`invoke_subagent`) | Exclusive ownership of `services/reconciliation/` (`uv run --no-sync`). Delivered 11 passing tests. |
| **3. Smoke** | Execution Orchestrator | Sequential | Created and ran `tests/e2e/smoke_slice1.py` (blocked by `frp-vm` disconnect). |
| **4. Review** | `Phase 2 Code Reviewer` | Fresh-context `code-reviewer` | Audited Phase 2 read-only against `AGENTS.md`, `docs/04-schemas/`, and `ADR-001`–`ADR-006`. |
| **5. Fixes & Gates** | Execution Orchestrator | Sequential | Fixed all High/Medium review findings, re-ran full workspace checks, updated `development-plan.md`. |

### Review Findings Fixed
1. **High — `services/reconciliation/src/reconciliation/main.py`:** Wired missing `OutboxPublisher` background task so outbox rows publish when running standalone.
2. **High — `tests/e2e/smoke_slice1.py`:** Wrapped `producer` in `DltPublisher(producer)` when constructing `ReconciliationService`.
3. **Medium — `services/reconciliation/src/reconciliation/api/routes.py`:** Wrapped `retry_failed_work` in `try ... finally: clear_correlation_id()`.

---

## 3. Verification Status

| Check | Result |
|---|---|
| `uv run --no-sync pytest -q` | **97 passed** (68 `platform_common` + 18 `record-intake` + 11 `reconciliation`) |
| `uv run --no-sync ruff check .` | **All checks passed** |
| `uv run --no-sync ruff format --check .` | **80 files already formatted** |
| `uv run --no-sync mypy libs services` | **Success: no issues found in 60 source files** |
| PostgreSQL 19 (5 DBs / 20 tables) | **Verified** (all owned by `frp_dev`) |
| `tests/e2e/smoke_slice1.py` (live Kafka) | **Passed (`SMOKE_OK`):** `MATCHED`, `AMOUNT_MISMATCH`, `DUPLICATE`, `REDELIVERED_IDENTICAL`, `REJECTED_CONFLICT`, `REJECTED_INVALID`, and `MISSING` → late `MATCHED(v2)` verified across live Kafka + PostgreSQL (`intake_outcomes_count: 11`, `kafka_events_observed: {'record-intake-outcomes': 3, 'accepted-source-records': 5, 'reconciliation-results': 7}`). |

---

## 4. Open Items Before Phase 3

1. Commit Phase 2 changes and replace `(uncommitted)` with the commit hash in `docs/05-delivery/development-plan.md`.
2. Proceed to Phase 3 (`services/discrepancy`, `services/reporting`, `services/audit`).
