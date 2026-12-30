# Local Infrastructure Topology

- **PostgreSQL 19.0 (Windows Host OS):** All 5 service databases (`intake_db`, `reconciliation_db`, `discrepancy_db`, `reporting_db`, `audit_db`) are hosted on the main Windows OS and owned by the non-superuser role `frp_dev`. Use the `my-postgres` MCP server for inspecting schemas and queries.
- **Infrastructure VM (`frp-vm`):** Ubuntu VM running in VirtualBox at `192.168.56.50`. Connect via `ssh frp-vm "<cmd>"` (alias, user, port, and key auth are configured locally in `~/.ssh/config`). Use this VM for Kafka, Kafka UI, Minikube, and other non-database infrastructure. **Do not** run PostgreSQL inside this VM.
- **Networking Notes:**
  - Kafka running on `frp-vm` must advertise `192.168.56.50:9092` (not `localhost`) so services on Windows can connect.
  - Services running inside `frp-vm` that need to reach PostgreSQL on Windows must use the VirtualBox Host-Only host IP (typically `192.168.56.1`), not `localhost`.
  - Keep credentials and local passwords only in `.env` (gitignored); never commit secrets or keys.

# Non-Negotiable Engineering Rules

1. **Runtime & Toolchain (`ADR-006`):**
   - Python **3.13** pinned via `.python-version` and managed in a single `uv` workspace.
   - Core stack: FastAPI, Pydantic v2, SQLAlchemy 2.0 (async) + `psycopg` v3 (`postgresql+psycopg://`), Alembic, `aiokafka`, `structlog`, `prometheus-client`.
   - On Windows, async `psycopg` requires `SelectorEventLoop` (not the default `ProactorEventLoop`).
   - Required quality gates before handing off changes: `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .`, and `uv run mypy libs services`.

2. **Money & Timestamps (`ADR-004`, `ADR-006`, `docs/04-schemas/`):**
   - Monetary amounts: always `decimal.Decimal` in Python, `NUMERIC(18, 2)` in PostgreSQL, and string-encoded exact decimals in JSON/Kafka (e.g., `"1500.00"`, strictly positive, at most 2 fractional digits) — **never `float`**.
   - Timestamps: always timezone-aware `datetime` / `TIMESTAMPTZ` (reject naive datetimes at every boundary).
   - Derive `reconciliation_period` (`YYYY-MM-DD`) in `ZoneInfo("Europe/Moscow")` (`tzdata` is included for Windows).

3. **Service Isolation & `libs/platform_common` Boundary (`ADR-005`):**
   - Strict DB-per-service isolation (`intake_db`, `reconciliation_db`, `discrepancy_db`, `reporting_db`, `audit_db`). Cross-database queries, joins, and foreign keys are forbidden.
   - `libs/platform_common` contains **strictly technical plumbing** (envelope metadata, `Decimal`/timezone validators, inbox/outbox helpers, Kafka producer/consumer/DLT wrappers, structured logging, health probes, Prometheus metrics). **Never** put domain models, domain enums, reconciliation rules, discrepancy states, or service-specific DB tables in `libs/platform_common`.
   - Each backend service maintains clean layers (`domain/`, `application/`, `infrastructure/`, `api/`) and its own independent Alembic `migrations/` directory.

4. **Messaging & Transactional Guarantees (`ADR-001`–`ADR-003`, `docs/04-schemas/kafka-events.md`):**
   - Kafka consumers must set `enable_auto_commit=False` and commit offsets **only after** the PostgreSQL transaction (inbox insert + business state mutation + outbox insert) commits.
   - Use `snake_case` field names and `UPPER_SNAKE_CASE` enum values everywhere.
   - Only additive optional fields are allowed within the same `schema_version`; consumers must ignore unknown fields (`extra="ignore"`).

5. **Contract Compliance & Security (`NFR-SEC-001`, `NFR-SEC-002`):**
   - All schemas, topics, headers, tables, and REST endpoints must match `docs/04-schemas/` (`kafka-events.md`, `database-schemas.md`, `rest-api.md`).
   - Never log credentials, passwords, tokens, cookies, or secrets; always propagate and bind `correlation_id` across logs, HTTP headers, and Kafka events.
   - Keep secrets and local passwords exclusively in `.env` (gitignored).

6. **Milestone Tracking (`docs/05-delivery/development-plan.md`):**
   - After completing a phase or milestone, **append** a new dated entry (`### YYYY-MM-DD — \`<commit>\` (<title>)`) with brief bullets to the `Progress Log (Append-Only)` section. Do not rewrite earlier entries or update it on minor edits (avoids merge conflicts in parallel work).

