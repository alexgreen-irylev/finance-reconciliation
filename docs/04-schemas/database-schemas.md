# PostgreSQL Database Schemas

This document defines the logical database schemas, constraints, indexes, and transactional invariants for all five isolated service databases (`PostgreSQL 17`).

Related documents:
- [System Design](../03-architecture/system-design.md)
- [ADR-001: Retry Routing and Dead-Letter Recovery Ownership](../03-architecture/decisions/ADR-001-retry-and-dlq-ownership.md)
- [ADR-002: Out-of-Order Cross-Topic Resilience in Reporting](../03-architecture/decisions/ADR-002-reporting-out-of-order-resilience.md)
- [ADR-003: Concurrency Control Between Specialist Resolutions and Late Records](../03-architecture/decisions/ADR-003-discrepancy-concurrency-control.md)
- [ADR-005: MVP Local Deployment Topology](../03-architecture/decisions/ADR-005-mvp-local-topology-and-shared-library.md) *(MVP study topology: 1 Postgres container hosting 5 isolated logical databases & roles)*
- [ADR-006: MVP Technology Stack](../03-architecture/decisions/ADR-006-technology-stack.md)

---

## 1. Global Database Rules

1. **Strict isolation:** Each service connects using its own database role to its own database (`intake_db`, `reconciliation_db`, `discrepancy_db`, `reporting_db`, `audit_db`). Cross-database queries and foreign keys are forbidden.
2. **Exact money types:** All monetary columns use `NUMERIC(18, 2)` with `CHECK (amount > 0)`. Never `REAL`, `DOUBLE PRECISION`, or `MONEY`.
3. **Timezone-aware timestamps:** All timestamps use `TIMESTAMPTZ` (`NFR-AUD-002`). Calendar reconciliation periods use `DATE` representing `Europe/Moscow` dates (`ADR-004`).
4. **Independent migrations:** Each service manages its own Alembic migration directory (`services/<service>/migrations/`).

---

## 2. Standard Transactional Inbox & Outbox Tables

Every service that consumes Kafka messages includes `inbox_events` (`Intake`, `Reconciliation`, `Discrepancy`, `Reporting`). Every service that publishes Kafka messages includes `outbox_events` (`Intake`, `Reconciliation`, `Discrepancy`).

```sql
-- Prevents duplicate processing under Kafka at-least-once delivery.
-- Inserted inside the SAME transaction as the business state mutation.
CREATE TABLE inbox_events (
    event_id      UUID        PRIMARY KEY,
    topic         TEXT        NOT NULL,
    partition     INTEGER     NOT NULL,
    kafka_offset  BIGINT      NOT NULL,
    processed_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Solves the dual-write problem: business state and outgoing Kafka events
-- commit atomically in PostgreSQL, then a background worker publishes rows.
CREATE TABLE outbox_events (
    id             BIGSERIAL   PRIMARY KEY,
    event_id       UUID        NOT NULL UNIQUE,
    topic          TEXT        NOT NULL,
    message_key    TEXT        NOT NULL,
    event_type     TEXT        NOT NULL,
    schema_version INTEGER     NOT NULL DEFAULT 1,
    correlation_id UUID        NOT NULL,
    payload        JSONB       NOT NULL,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    published_at   TIMESTAMPTZ NULL
);

-- Partial index keeps polling fast even when millions of published rows exist.
-- Outbox worker queries with:
--   SELECT ... FROM outbox_events WHERE published_at IS NULL
--   ORDER BY id LIMIT 100 FOR UPDATE SKIP LOCKED;
CREATE INDEX idx_outbox_unpublished
    ON outbox_events (id)
    WHERE published_at IS NULL;
```

---

## 3. `intake_db` — Record Intake Service

**Owns:** Source-record identity (`(source_system, source_record_id)`), immutable accepted source values (`BRULE-010`), and every receipt outcome (`NFR-REL-001`).

```sql
CREATE TABLE accepted_source_records (
    accepted_record_id       UUID           PRIMARY KEY,
    source_system            TEXT           NOT NULL CHECK (source_system IN ('PPS', 'OMS')),
    source_record_id         TEXT           NOT NULL,
    common_payment_reference TEXT           NOT NULL,
    reconciliation_period    DATE           NOT NULL,
    amount                   NUMERIC(18, 2) NOT NULL CHECK (amount > 0),
    currency                 TEXT           NOT NULL CHECK (currency = 'RUB'),
    occurrence_time          TIMESTAMPTZ    NOT NULL,
    source_produced_time     TIMESTAMPTZ    NOT NULL,
    receipt_time             TIMESTAMPTZ    NOT NULL,
    canonical_payload_hash   TEXT           NOT NULL, -- SHA-256 of canonical business attributes for fast redelivery vs conflict check
    correlation_id           UUID           NOT NULL,
    created_at               TIMESTAMPTZ    NOT NULL DEFAULT now(),

    CONSTRAINT uq_accepted_source_identity UNIQUE (source_system, source_record_id)
);

CREATE TABLE intake_outcomes (
    outcome_id               UUID        PRIMARY KEY,
    source_event_id          UUID        NULL,
    source_system            TEXT        NULL,
    source_record_id         TEXT        NULL,
    common_payment_reference TEXT        NULL,
    reconciliation_period    DATE        NULL,
    outcome                  TEXT        NOT NULL CHECK (outcome IN (
                                'ACCEPTED',
                                'REJECTED_INVALID',
                                'REJECTED_UNSUPPORTED_SOURCE',
                                'REDELIVERED_IDENTICAL',
                                'REJECTED_CONFLICT',
                                'FAILED'
                             )),
    reason_code              TEXT        NULL,
    reason_message           TEXT        NULL,
    raw_payload              JSONB       NOT NULL,
    receipt_time             TIMESTAMPTZ NOT NULL,
    correlation_id           UUID        NOT NULL,
    created_at               TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_intake_outcomes_source
    ON intake_outcomes (source_system, source_record_id, receipt_time DESC);
CREATE INDEX idx_intake_outcomes_ref
    ON intake_outcomes (common_payment_reference, receipt_time DESC)
    WHERE common_payment_reference IS NOT NULL;
```

**Key invariants:**
- `accepted_source_records` is **append-only** (no `UPDATE` or `DELETE` paths in the application).
- When a duplicate `(source_system, source_record_id)` arrives, `INSERT ... ON CONFLICT DO NOTHING` atomically detects the existing row, then compares `canonical_payload_hash`: equal → `REDELIVERED_IDENTICAL` (no new outbox event to `accepted-source-records`); different → `REJECTED_CONFLICT` (`FR-004`, `UC-002`).

---

## 4. `reconciliation_db` — Reconciliation Service

**Owns:** Payment groups (`(common_payment_reference, reconciliation_period)`), current results, append-only result history, deadline tracking, and failed reconciliation recovery state (`ADR-001`).

```sql
CREATE TABLE payment_groups (
    payment_group_id         UUID        PRIMARY KEY,
    common_payment_reference TEXT        NOT NULL,
    reconciliation_period    DATE        NOT NULL,
    current_result_type      TEXT        NOT NULL CHECK (current_result_type IN (
                                'WAITING', 'MATCHED', 'MISSING', 'AMOUNT_MISMATCH', 'DUPLICATE'
                             )),
    result_version           INTEGER     NOT NULL DEFAULT 1 CHECK (result_version >= 1),
    rule_version             TEXT        NOT NULL,
    deadline_at              TIMESTAMPTZ NOT NULL, -- Europe/Moscow (reconciliation_period + 2 days 00:00:00+03:00)
    explanation              TEXT        NOT NULL,
    evaluated_at             TIMESTAMPTZ NOT NULL,
    created_at               TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at               TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT uq_payment_group_key UNIQUE (common_payment_reference, reconciliation_period)
);

-- Critical index for the scheduled deadline worker (NFR-PERF-003: convert 95% within 5 minutes).
-- Worker claims expired batches with:
--   SELECT payment_group_id FROM payment_groups
--   WHERE current_result_type = 'WAITING' AND deadline_at <= now()
--   ORDER BY deadline_at LIMIT 200 FOR UPDATE SKIP LOCKED;
CREATE INDEX idx_payment_groups_waiting_deadline
    ON payment_groups (deadline_at)
    WHERE current_result_type = 'WAITING';

CREATE TABLE group_source_records (
    accepted_record_id   UUID           PRIMARY KEY,
    payment_group_id     UUID           NOT NULL REFERENCES payment_groups (payment_group_id),
    source_system        TEXT           NOT NULL CHECK (source_system IN ('PPS', 'OMS')),
    source_record_id     TEXT           NOT NULL,
    amount               NUMERIC(18, 2) NOT NULL CHECK (amount > 0),
    currency             TEXT           NOT NULL CHECK (currency = 'RUB'),
    occurrence_time      TIMESTAMPTZ    NOT NULL,
    source_produced_time TIMESTAMPTZ    NOT NULL,
    receipt_time         TIMESTAMPTZ    NOT NULL,
    added_at             TIMESTAMPTZ    NOT NULL DEFAULT now(),

    CONSTRAINT uq_group_source_identity UNIQUE (source_system, source_record_id)
);

CREATE INDEX idx_group_source_records_group
    ON group_source_records (payment_group_id);

CREATE TABLE reconciliation_result_history (
    history_id         UUID        PRIMARY KEY,
    payment_group_id   UUID        NOT NULL REFERENCES payment_groups (payment_group_id),
    result_version     INTEGER     NOT NULL CHECK (result_version >= 1),
    result_type        TEXT        NOT NULL CHECK (result_type IN (
                          'WAITING', 'MATCHED', 'MISSING', 'AMOUNT_MISMATCH', 'DUPLICATE'
                       )),
    trigger_reason     TEXT        NOT NULL CHECK (trigger_reason IN (
                          'RECORD_ACCEPTED', 'DEADLINE_EXPIRED', 'MANUAL_RETRY'
                       )),
    rule_version       TEXT        NOT NULL,
    explanation        TEXT        NOT NULL,
    evidence_snapshot  JSONB       NOT NULL,
    evaluated_at       TIMESTAMPTZ NOT NULL,
    correlation_id     UUID        NOT NULL,

    CONSTRAINT uq_result_history_version UNIQUE (payment_group_id, result_version)
);

-- Owns dead-letter tracking and atomic retry locking (ADR-001, UC-009).
CREATE TABLE failed_work (
    failed_work_id           UUID        PRIMARY KEY,
    source_topic             TEXT        NOT NULL,
    source_event_id          UUID        NULL,
    message_key              TEXT        NOT NULL,
    common_payment_reference TEXT        NULL,
    reconciliation_period    DATE        NULL,
    status                   TEXT        NOT NULL CHECK (status IN (
                                'FAILED_ELIGIBLE',
                                'FAILED_NON_RETRYABLE',
                                'RETRY_IN_PROGRESS',
                                'COMPLETED'
                             )),
    is_retryable             BOOLEAN     NOT NULL,
    failure_code             TEXT        NOT NULL,
    failure_reason           TEXT        NOT NULL,
    raw_event_payload        JSONB       NOT NULL,
    attempt_count            INTEGER     NOT NULL DEFAULT 1,
    last_actor               TEXT        NULL,
    correlation_id           UUID        NOT NULL,
    created_at               TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at               TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at             TIMESTAMPTZ NULL
);

CREATE INDEX idx_failed_work_status
    ON failed_work (status, created_at DESC);
```

---

## 5. `discrepancy_db` — Discrepancy Service

**Owns:** Manual investigation lifecycle (`OPEN`, `IN_REVIEW`, `RESOLVED`, `REOPENED`), historical flag (`is_active`), optimistic concurrency control (`ADR-003`), and HTTP idempotency keys.

```sql
CREATE TABLE discrepancies (
    discrepancy_id             UUID        PRIMARY KEY,
    common_payment_reference   TEXT        NOT NULL,
    reconciliation_period      DATE        NOT NULL,
    is_active                  BOOLEAN     NOT NULL DEFAULT true,
    investigation_status       TEXT        NOT NULL CHECK (investigation_status IN (
                                  'OPEN', 'IN_REVIEW', 'RESOLVED', 'REOPENED'
                               )),
    current_result_type        TEXT        NOT NULL CHECK (current_result_type IN (
                                  'MISSING', 'AMOUNT_MISMATCH', 'DUPLICATE', 'MATCHED'
                               )),
    latest_result_version      INTEGER     NOT NULL CHECK (latest_result_version >= 1),
    version                    INTEGER     NOT NULL DEFAULT 1 CHECK (version >= 1), -- Optimistic lock (ADR-003)
    current_resolution_category TEXT       NULL CHECK (current_resolution_category IN (
                                  'SOURCE_SYSTEM_ERROR', 'PROVIDER_DELAY', 'DUPLICATE_CONFIRMED',
                                  'MANUAL_ADJUSTMENT', 'FALSE_POSITIVE', 'OTHER'
                               )),
    current_resolution_comment TEXT        NULL,
    resolved_by                TEXT        NULL,
    resolved_at                TIMESTAMPTZ NULL,
    opened_at                  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at                 TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT uq_discrepancy_group UNIQUE (common_payment_reference, reconciliation_period)
);

CREATE TABLE discrepancy_history (
    history_id          UUID        PRIMARY KEY,
    discrepancy_id      UUID        NOT NULL REFERENCES discrepancies (discrepancy_id),
    discrepancy_version INTEGER     NOT NULL,
    event_type          TEXT        NOT NULL CHECK (event_type IN (
                           'DISCREPANCY_OPENED', 'DISCREPANCY_UPDATED',
                           'INVESTIGATION_STARTED', 'DISCREPANCY_RESOLVED',
                           'DISCREPANCY_REOPENED', 'DISCREPANCY_HISTORICAL'
                        )),
    from_status         TEXT        NULL,
    to_status           TEXT        NOT NULL,
    is_active           BOOLEAN     NOT NULL,
    result_type         TEXT        NOT NULL,
    result_version      INTEGER     NOT NULL,
    resolution_category TEXT        NULL,
    resolution_comment  TEXT        NULL,
    actor               TEXT        NOT NULL,
    correlation_id      UUID        NOT NULL,
    occurred_at         TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT uq_discrepancy_history_ver UNIQUE (discrepancy_id, discrepancy_version)
);

-- Atomic HTTP Idempotency-Key guard for state-changing specialist commands.
CREATE TABLE http_idempotency_keys (
    idempotency_key TEXT        PRIMARY KEY,
    actor           TEXT        NOT NULL,
    endpoint        TEXT        NOT NULL,
    request_hash    TEXT        NOT NULL, -- Reject same key with different payload -> 422
    status          TEXT        NOT NULL CHECK (status IN ('IN_PROGRESS', 'COMPLETED')),
    response_status INTEGER     NULL,
    response_body   JSONB       NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at      TIMESTAMPTZ NOT NULL
);

CREATE INDEX idx_http_idempotency_expires
    ON http_idempotency_keys (expires_at);
```

---

## 6. `reporting_db` — Reporting Service (CQRS Read Model)

**Owns:** Eventually consistent projections optimized for specialist filtering, period statistics, detail explanations (`FR-015`–`FR-017`), and `NFR-PERF-004` (up to 1M records, p95 ≤ 2s).

- Includes `inbox_events`; does **not** need `outbox_events` (read-only consumer).
- Designed for **out-of-order cross-topic upserts** (`ADR-002`): `result_version` and `discrepancy_version` are nullable until each topic's first event arrives.

```sql
CREATE TABLE group_projections (
    common_payment_reference    TEXT        NOT NULL,
    reconciliation_period       DATE        NOT NULL,
    payment_group_id            UUID        NULL,

    -- Reconciliation projection (updated only if incoming.result_version > COALESCE(result_version, 0))
    current_result_type         TEXT        NULL CHECK (current_result_type IN (
                                   'WAITING', 'MATCHED', 'MISSING', 'AMOUNT_MISMATCH', 'DUPLICATE'
                                )),
    result_version              INTEGER     NULL,
    rule_version                TEXT        NULL,
    deadline_at                 TIMESTAMPTZ NULL,
    explanation                 TEXT        NULL,
    comparison_json             JSONB       NULL,
    evaluated_at                TIMESTAMPTZ NULL,

    -- Discrepancy projection (updated only if incoming.discrepancy_version > COALESCE(discrepancy_version, 0))
    discrepancy_id              UUID        NULL,
    discrepancy_version         INTEGER     NULL,
    is_discrepancy_active       BOOLEAN     NULL,
    investigation_status        TEXT        NULL CHECK (investigation_status IN (
                                   'OPEN', 'IN_REVIEW', 'RESOLVED', 'REOPENED'
                                )),
    resolution_category         TEXT        NULL,
    resolution_comment          TEXT        NULL,
    resolved_by                 TEXT        NULL,
    resolved_at                 TIMESTAMPTZ NULL,

    -- Denormalized source presence flags for fast FR-016 source filtering
    has_pps                     BOOLEAN     NOT NULL DEFAULT false,
    has_oms                     BOOLEAN     NOT NULL DEFAULT false,
    source_records_snapshot     JSONB       NOT NULL DEFAULT '[]'::jsonb,

    updated_at                  TIMESTAMPTZ NOT NULL DEFAULT now(),

    PRIMARY KEY (reconciliation_period, common_payment_reference)
);

-- Tailored indexes for NFR-PERF-004 (1M records, p95 <= 2s) and FR-015 / FR-016 filters:
CREATE INDEX idx_proj_period_result
    ON group_projections (reconciliation_period, current_result_type, evaluated_at DESC);

CREATE INDEX idx_proj_period_investigation
    ON group_projections (reconciliation_period, investigation_status, evaluated_at DESC)
    WHERE is_discrepancy_active = true;

CREATE INDEX idx_proj_reference_lookup
    ON group_projections (common_payment_reference, reconciliation_period DESC);

CREATE INDEX idx_proj_period_sources
    ON group_projections (reconciliation_period, has_pps, has_oms);

-- Chronological detail timeline per payment group (FR-017: results, investigations, rejections, retries).
CREATE TABLE group_timeline_events (
    event_id                 UUID        PRIMARY KEY,
    reconciliation_period    DATE        NULL,
    common_payment_reference TEXT        NOT NULL,
    event_category           TEXT        NOT NULL CHECK (event_category IN (
                                'INTAKE', 'RECONCILIATION', 'DISCREPANCY', 'PROCESSING'
                             )),
    event_type               TEXT        NOT NULL,
    summary                  TEXT        NOT NULL,
    actor                    TEXT        NULL,
    details_json             JSONB       NOT NULL,
    event_time               TIMESTAMPTZ NOT NULL,
    correlation_id           UUID        NOT NULL
);

CREATE INDEX idx_timeline_ref_time
    ON group_timeline_events (common_payment_reference, reconciliation_period, event_time ASC);

-- Read view of failed reconciliation work for operator retry UI (UC-009).
CREATE TABLE failed_work_views (
    failed_work_id           UUID        PRIMARY KEY,
    service_name             TEXT        NOT NULL,
    source_topic             TEXT        NOT NULL,
    common_payment_reference TEXT        NULL,
    reconciliation_period    DATE        NULL,
    status                   TEXT        NOT NULL,
    is_retryable             BOOLEAN     NOT NULL,
    attempt_count            INTEGER     NOT NULL,
    failure_code             TEXT        NOT NULL,
    failure_reason           TEXT        NOT NULL,
    last_actor               TEXT        NULL,
    last_event_time          TIMESTAMPTZ NOT NULL,
    updated_at               TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_failed_work_views_status
    ON failed_work_views (status, last_event_time DESC);
```

**Why `PRIMARY KEY (reconciliation_period, common_payment_reference)`?**
Almost every specialist screen (`UC-007`) starts by selecting a `reconciliation_period`. Putting `reconciliation_period` first in the composite primary key clusters each day's groups together on disk, keeping period statistics (`GROUP BY current_result_type` and `GROUP BY investigation_status WHERE is_discrepancy_active = true`) well under the 2-second p95 target at 1M records.

---

## 7. `audit_db` — Audit Service

**Owns:** Immutable, append-only audit trail across every topic (`FR-020`, `NFR-AUD-001`–`003`).

- `event_id PRIMARY KEY` serves as the atomic deduplication guard (`INSERT ... ON CONFLICT (event_id) DO NOTHING`), so no separate `inbox_events` table is required.
- No `outbox_events` table is required (Audit produces no Kafka events).

```sql
CREATE TABLE audit_events (
    event_id       UUID        PRIMARY KEY,
    topic          TEXT        NOT NULL,
    event_type     TEXT        NOT NULL,
    schema_version INTEGER     NOT NULL,
    business_key   TEXT        NOT NULL,
    subject_type   TEXT        NOT NULL CHECK (subject_type IN (
                      'SOURCE_RECORD', 'PAYMENT_GROUP', 'DISCREPANCY', 'FAILED_WORK'
                   )),
    subject_id     TEXT        NOT NULL,
    actor          TEXT        NOT NULL, -- username or 'system:<service-name>'
    producer       TEXT        NOT NULL,
    correlation_id UUID        NOT NULL,
    event_time     TIMESTAMPTZ NOT NULL, -- Authoritative timeline sort key (ADR-002)
    ingested_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    payload        JSONB       NOT NULL
);

CREATE INDEX idx_audit_business_key_time
    ON audit_events (business_key, event_time ASC);

CREATE INDEX idx_audit_correlation_time
    ON audit_events (correlation_id, event_time ASC);

CREATE INDEX idx_audit_event_time
    ON audit_events (event_time DESC);
```
