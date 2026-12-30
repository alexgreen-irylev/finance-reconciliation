# Database Data Model

A concise view of the **logical** and **physical** layers across all 5 service databases.  
For full SQL definitions, see [database-schemas.md](database-schemas.md).

---

## 1. Logical Layer (What data exists & who owns it)

Each service owns one database. Services **never** share tables or foreign keys—they link data only through Kafka events using business keys.

```mermaid
flowchart LR
    I[intake_db<br/>Source records & outcomes] -->|accepted-source-records| R[reconciliation_db<br/>Groups, results & retries]
    R -->|reconciliation-results| D[discrepancy_db<br/>Investigations & resolutions]
    I & R & D -->|all events| RP[reporting_db<br/>Read model for UI]
    I & R & D -->|all events| A[audit_db<br/>Append-only event log]
```

### Entities & Relationships

#### `intake_db` — Record Intake
Stores valid accepted records (immutable) and every receipt/rejection outcome.

```mermaid
erDiagram
    ACCEPTED_SOURCE_RECORD {
        uuid accepted_record_id PK
        string source_system
        string source_record_id
        string common_payment_reference
        date reconciliation_period
        decimal amount
        timestamptz occurrence_time
        string payload_hash
    }
    INTAKE_OUTCOME {
        uuid outcome_id PK
        string source_system
        string source_record_id
        string outcome
        string reason_code
        timestamptz receipt_time
    }
    ACCEPTED_SOURCE_RECORD ||..o{ INTAKE_OUTCOME : "logical link"
```

#### `reconciliation_db` — Reconciliation
Groups accepted records by `(payment reference, period)`, evaluates rules, keeps full result history, and tracks failed jobs for retry.

```mermaid
erDiagram
    PAYMENT_GROUP {
        uuid payment_group_id PK
        string common_payment_reference
        date reconciliation_period
        string current_result_type
        int result_version
        timestamptz deadline_at
    }
    GROUP_SOURCE_RECORD {
        uuid accepted_record_id PK
        uuid payment_group_id FK
        string source_system
        string source_record_id
        decimal amount
    }
    RECONCILIATION_RESULT_HISTORY {
        uuid history_id PK
        uuid payment_group_id FK
        int result_version
        string result_type
        string trigger_reason
        timestamptz evaluated_at
    }
    FAILED_WORK {
        uuid failed_work_id PK
        string status
        bool is_retryable
        string failure_code
        int attempt_count
    }
    PAYMENT_GROUP ||--|{ GROUP_SOURCE_RECORD : "contains"
    PAYMENT_GROUP ||--|{ RECONCILIATION_RESULT_HISTORY : "versions"
```

#### `discrepancy_db` — Discrepancy Management
Tracks manual investigations separately from automated reconciliation results.

```mermaid
erDiagram
    DISCREPANCY {
        uuid discrepancy_id PK
        string common_payment_reference
        date reconciliation_period
        bool is_active
        string investigation_status
        int latest_result_version
        int version "optimistic lock"
        string resolution_category
    }
    DISCREPANCY_HISTORY {
        uuid history_id PK
        uuid discrepancy_id FK
        int discrepancy_version
        string to_status
        string actor
        timestamptz occurred_at
    }
    HTTP_IDEMPOTENCY_KEY {
        string idempotency_key PK
        string request_hash
        string status
    }
    DISCREPANCY ||--|{ DISCREPANCY_HISTORY : "transitions"
```

#### `reporting_db` (UI Read Model) & `audit_db` (Event Log)
`reporting_db` denormalizes data for fast UI queries; `audit_db` stores one flat append-only log.

```mermaid
erDiagram
    GROUP_PROJECTION {
        date reconciliation_period PK
        string common_payment_reference PK
        string current_result_type
        string investigation_status
        bool is_discrepancy_active
        bool has_pps
        bool has_oms
    }
    GROUP_TIMELINE_EVENT {
        uuid event_id PK
        date reconciliation_period
        string common_payment_reference
        string event_category
        timestamptz event_time
    }
    FAILED_WORK_VIEW {
        uuid failed_work_id PK
        string status
        string failure_code
        timestamptz last_event_time
    }
    AUDIT_EVENT {
        uuid event_id PK
        string topic
        string event_type
        string business_key
        string actor
        timestamptz event_time
    }
    GROUP_PROJECTION ||..o{ GROUP_TIMELINE_EVENT : "logical link"
```

---

## 2. Physical Layer (How it's stored in PostgreSQL)

### Shared Messaging Tables
Every database that consumes/publishes Kafka events adds technical tables in the same DB transaction as business writes:

```mermaid
flowchart LR
    K1[Kafka In] --> IN[inbox_events<br/>PK: event_id]
    IN --> B[Business Tables]
    B --> OUT[outbox_events<br/>Partial idx: unpublished]
    OUT -->|background worker| K2[Kafka Out]
```

- **`inbox_events`:** `intake_db`, `reconciliation_db`, `discrepancy_db`, `reporting_db` (stops duplicate processing).
- **`outbox_events`:** `intake_db`, `reconciliation_db`, `discrepancy_db` (prevents lost events on crash).
- `audit_db` uses `audit_events.event_id` directly as its PK instead of `inbox_events`.

### Storage & Tuning Summary

- **Types:** `UUID` for IDs, `NUMERIC(18, 2)` for RUB money (exact, never `float`), `TIMESTAMPTZ` for timestamps, `DATE` for `Europe/Moscow` periods, `TEXT + CHECK` for enums, `JSONB` for raw payloads/snapshots.
- **Uniqueness guards:**
  - `intake_db`: `(source_system, source_record_id)` prevents duplicate accepted records.
  - `reconciliation_db`: `(common_payment_reference, reconciliation_period)` ensures one group per payment per day.
  - `discrepancy_db`: `version` column prevents stale UI resolutions from overwriting late Kafka updates.
- **Key indexes:**
  - Partial index on `outbox_events` (`WHERE published_at IS NULL`) for fast background polling.
  - Partial index on `payment_groups` (`WHERE current_result_type = 'WAITING'`) for deadline expiry checks.
  - Composite PK `(reconciliation_period, common_payment_reference)` on `group_projections` so daily stats and filters stay fast.
  - Partial index on `group_projections` (`WHERE is_discrepancy_active = true`) for active discrepancy filtering.
- **Append-only vs. Mutable:**
  - *Never modified:* `accepted_source_records`, `intake_outcomes`, `group_source_records`, `reconciliation_result_history`, `discrepancy_history`, `audit_events`.
  - *Updated with guards:* `payment_groups` (`result_version`), `discrepancies` (`version`), `failed_work` (status transitions), `group_projections` (versioned upserts).
- **Deployment:**
  - *Local MVP:* 1 PostgreSQL server, 5 databases, 1 non-superuser role (`frp_dev`).
  - *Production (`ADR-005`):* 1 cluster + 1 least-privilege role per service, plus time partitioning on high-growth log tables.
