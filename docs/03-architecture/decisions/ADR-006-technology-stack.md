# ADR-006: MVP Technology Stack

## Status
Accepted

## Date
2026-12-27

## Context
We are selecting the technology stack for the Financial Reconciliation Platform MVP. Key constraints and goals:
- **Educational clarity:** The stack should make core software engineering concepts (Transactional Inbox/Outbox, idempotent Kafka consumers, CQRS projections, optimistic locking, migrations, observability) explicit and readable without excessive framework magic.
- **Financial correctness:** Exact decimal arithmetic for RUB amounts to two decimal places (`BRULE-004`, `FR-003`) and strict timezone-aware timestamps (`BRULE-008`, `NFR-AUD-002`).
- **Performance targets:** Sustain 100 source records/sec for 10 minutes (`NFR-PERF-001`), p95 reconciliation ≤ 5s (`NFR-PERF-002`), and p95 query latency ≤ 2s over up to 1M records (`NFR-PERF-004`).
- **Local developer ergonomics (`NFR-PORT-001`):** The current workstation already has **Python**, **`uv`**, **Docker**, and **Git** installed (with no local Node.js, Go, Java, or .NET toolchain installed).

## Decision (Recommended MVP Stack)

| Layer | Choice | Why this choice |
|---|---|---|
| **Language & Runtime** | **Python 3.13** *(in Docker & via `uv`)* | Already available locally with `uv`; concise, readable for learning distributed patterns; native `decimal.Decimal` prevents binary floating-point rounding bugs. Pinning Python 3.13 in Docker/project config avoids C-extension wheel gaps on bleeding-edge Python releases. |
| **Package & Workspace Manager** | **`uv`** | Fast, deterministic lockfiles (`uv.lock`), native monorepo workspace support for 5 services + `libs/platform_common`, and automatic Python version management. |
| **HTTP API Framework** | **FastAPI + Pydantic v2 + Uvicorn** | Strict request/response validation, automatic OpenAPI docs (`/docs`), native `async/await`, and Pydantic v2 models double as event-payload validators (`Decimal`, timezone-aware `datetime`). |
| **Database** | **PostgreSQL 17** | Strong ACID transactions (essential for Inbox + state change + Outbox atomicity), exact `NUMERIC(18, 2)` money columns, `TIMESTAMPTZ`, partial/composite indexes for `NFR-PERF-004`, and `SELECT ... FOR UPDATE SKIP LOCKED` for outbox/deadline workers. |
| **DB Access & Migrations** | **SQLAlchemy 2.0 (async) + `psycopg` v3 + Alembic** | Explicit SQL/ORM control without hiding transaction boundaries; each service maintains its own independent Alembic migration history against its own database. |
| **Message Broker** | **Apache Kafka (`apache/kafka` in KRaft mode)** | Official ZooKeeper-free Kafka image; matches `system-design.md` directly. Paired with **Kafbat UI** (or Redpanda Console) in Docker Compose to inspect topics, partition keys, and consumer lag visually. |
| **Python Kafka Client** | **`aiokafka`** *(production alternative: `confluent-kafka`)* | Idiomatic `asyncio` API with explicit manual offset commits (`enable_auto_commit=False`), easy to integrate with FastAPI background lifespans and clean to read while learning. `confluent-kafka` (`librdkafka`) is documented as the production upgrade path for ultra-high throughput or Schema Registry integration. |
| **Event Serialization** | **JSON + versioned Pydantic / JSON Schema** | Human-readable in Kafka UI while debugging and learning; every envelope includes `schema_version` for backward compatibility. |
| **API Gateway** | **Nginx** | Lightweight reverse proxy exposing a single origin (`http://localhost:8080`) that routes `/api/reports/*` → `Reporting`, `/api/discrepancies/*` → `Discrepancy`, `/api/reconciliation/*` → `Reconciliation`, and `/` → `Web UI`. Avoids CORS boilerplate and teaches standard gateway routing. |
| **Web UI** | **FastAPI + Jinja2 + HTMX** *(or React + TypeScript in Docker if SPA practice is desired)* | Lets us build the specialist dashboard, filters, detail view, discrepancy resolution form, and retry controls with zero Node.js toolchain overhead, keeping focus on backend/architecture engineering. |
| **Auth (MVP)** | **JWT (HS256/RS256) + HTTP-only cookie for UI** | Satisfies `FR-019` and `NFR-SEC-001` cleanly with pre-seeded demo `specialist` and `operator` accounts; passes actor identity into audit logs (`FR-020`). |
| **Observability** | **`structlog` + `prometheus-client` + `/health/live`, `/health/ready`** | Structured JSON logs with `correlation_id` (excluding secrets per `NFR-SEC-002`) and standard Prometheus metrics (`NFR-OBS-001`, `NFR-OBS-002`). |
| **Testing & Quality** | **`pytest` + `pytest-asyncio` + `testcontainers` + `ruff` + `mypy`** | Unit tests for pure reconciliation rules (fast, zero I/O) + real PostgreSQL & Kafka integration tests via `testcontainers` to verify idempotency, retries, and restarts (`NFR-REL-001`–`002`). |

### Money and Timestamp Rules (Enforced Stack-Wide)
- **Amounts:** Always `decimal.Decimal` in Python, `NUMERIC(18, 2)` in PostgreSQL, and string-encoded decimals (e.g., `"1250.50"`) in JSON/Kafka payloads. **Never `float`.**
- **Timestamps:** Always timezone-aware `datetime` (rejected by Pydantic if naive), stored as `TIMESTAMPTZ` in PostgreSQL, serialized as ISO-8601 with offset in JSON, and converted to `zoneinfo.ZoneInfo("Europe/Moscow")` for period calculation (`ADR-004`).

## Alternatives Considered

### Backend Language: Go
- **Pros:** Strong static typing, tiny Docker images, excellent concurrency and Kafka performance (`franz-go` / `segmentio/kafka-go`).
- **Cons:** Go toolchain is not currently installed locally; more verbose error-handling/serialization boilerplate for an educational MVP.
- **Verdict:** Strong alternative if your goal is specifically to learn Go; otherwise Python gets us to real distributed-systems patterns faster.

### Backend Language: Java / Kotlin + Spring Boot
- **Pros:** Industry standard in enterprise finance and Kafka (`Spring Kafka`, `BigDecimal`, mature ecosystems).
- **Cons:** JDK/Maven not installed locally; running 5 JVM microservices + Kafka + Postgres simultaneously is heavy on local RAM and startup time.
- **Verdict:** Great production choice for large enterprise teams, heavier than needed for a solo local pet project.

### Backend Language: TypeScript / Node.js
- **Pros:** Single language across backend and a React/Next.js frontend.
- **Cons:** Node/npm not installed locally; JavaScript `number` is IEEE-754 float (requires third-party decimal libraries like `decimal.js` everywhere); Kafka client ecosystem (`kafkajs`) is less actively maintained than Python/Java/Go clients.
- **Verdict:** Better fit for frontend-heavy apps than financial stream processing.

### Frontend: React + TypeScript (Vite) vs. Jinja2 + HTMX
- **Pros of React/Vite:** Industry-standard SPA architecture; good practice if you want frontend engineering experience alongside backend.
- **Cons of React/Vite:** Requires installing Node.js or building inside Docker, adds build tooling, client state management, and extra scope when the core learning goals are Kafka, reconciliation, and distributed architecture.
- **Verdict:** Default to **Jinja2 + HTMX** for MVP simplicity, with an open option to swap to React + Vite if you explicitly want SPA practice.

### Event Format: Avro / Protobuf + Schema Registry vs. JSON Schema
- **Pros of Avro/Protobuf:** Compact binary payloads, strict schema evolution enforced at the broker/registry layer.
- **Cons:** Adds an extra Schema Registry container and binary decoding step while learning Kafka basics.
- **Verdict:** Use versioned **JSON + Pydantic/JSON Schema** for MVP clarity; note Avro/Protobuf + Schema Registry as the production upgrade path (see [ADR-005](ADR-005-mvp-local-topology-and-shared-library.md)).

## Consequences
- Every service follows the same clean internal structure (`domain/`, `application/`, `infrastructure/`, `api/`) so patterns learned in Slice 1 (`Record Intake` + `Reconciliation`) transfer directly to later services built via `/swarm`.
- Once confirmed, we will flip this ADR's status from `Proposed` to `Accepted` and scaffold the `uv` workspace and `docker-compose.yml`.
