-- Target database: reporting_db
-- Matches docs/04-schemas/database-schemas.md (Sections 2 & 6).

CREATE TABLE IF NOT EXISTS inbox_events (
    event_id      UUID        PRIMARY KEY,
    topic         TEXT        NOT NULL,
    partition     INTEGER     NOT NULL,
    kafka_offset  BIGINT      NOT NULL,
    processed_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS group_projections (
    common_payment_reference    TEXT        NOT NULL,
    reconciliation_period       DATE        NOT NULL,
    payment_group_id            UUID        NULL,

    current_result_type         TEXT        NULL CHECK (current_result_type IN (
                                   'WAITING', 'MATCHED', 'MISSING', 'AMOUNT_MISMATCH', 'DUPLICATE'
                                )),
    result_version              INTEGER     NULL,
    rule_version                TEXT        NULL,
    deadline_at                 TIMESTAMPTZ NULL,
    explanation                 TEXT        NULL,
    comparison_json             JSONB       NULL,
    evaluated_at                TIMESTAMPTZ NULL,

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

    has_pps                     BOOLEAN     NOT NULL DEFAULT false,
    has_oms                     BOOLEAN     NOT NULL DEFAULT false,
    source_records_snapshot     JSONB       NOT NULL DEFAULT '[]'::jsonb,

    updated_at                  TIMESTAMPTZ NOT NULL DEFAULT now(),

    PRIMARY KEY (reconciliation_period, common_payment_reference)
);

CREATE INDEX IF NOT EXISTS idx_proj_period_result
    ON group_projections (reconciliation_period, current_result_type, evaluated_at DESC);

CREATE INDEX IF NOT EXISTS idx_proj_period_investigation
    ON group_projections (reconciliation_period, investigation_status, evaluated_at DESC)
    WHERE is_discrepancy_active = true;

CREATE INDEX IF NOT EXISTS idx_proj_reference_lookup
    ON group_projections (common_payment_reference, reconciliation_period DESC);

CREATE INDEX IF NOT EXISTS idx_proj_period_sources
    ON group_projections (reconciliation_period, has_pps, has_oms);

CREATE TABLE IF NOT EXISTS group_timeline_events (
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

CREATE INDEX IF NOT EXISTS idx_timeline_ref_time
    ON group_timeline_events (common_payment_reference, reconciliation_period, event_time ASC);

CREATE TABLE IF NOT EXISTS failed_work_views (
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

CREATE INDEX IF NOT EXISTS idx_failed_work_views_status
    ON failed_work_views (status, last_event_time DESC);
