-- Target database: reconciliation_db
-- Matches docs/04-schemas/database-schemas.md (Sections 2 & 4).

CREATE TABLE IF NOT EXISTS inbox_events (
    event_id      UUID        PRIMARY KEY,
    topic         TEXT        NOT NULL,
    partition     INTEGER     NOT NULL,
    kafka_offset  BIGINT      NOT NULL,
    processed_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS outbox_events (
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

CREATE INDEX IF NOT EXISTS idx_outbox_unpublished
    ON outbox_events (id)
    WHERE published_at IS NULL;

CREATE TABLE IF NOT EXISTS payment_groups (
    payment_group_id         UUID        PRIMARY KEY,
    common_payment_reference TEXT        NOT NULL,
    reconciliation_period    DATE        NOT NULL,
    current_result_type      TEXT        NOT NULL CHECK (current_result_type IN (
                                'WAITING', 'MATCHED', 'MISSING', 'AMOUNT_MISMATCH', 'DUPLICATE'
                             )),
    result_version           INTEGER     NOT NULL DEFAULT 1 CHECK (result_version >= 1),
    rule_version             TEXT        NOT NULL,
    deadline_at              TIMESTAMPTZ NOT NULL,
    explanation              TEXT        NOT NULL,
    evaluated_at             TIMESTAMPTZ NOT NULL,
    created_at               TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at               TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT uq_payment_group_key UNIQUE (common_payment_reference, reconciliation_period)
);

CREATE INDEX IF NOT EXISTS idx_payment_groups_waiting_deadline
    ON payment_groups (deadline_at)
    WHERE current_result_type = 'WAITING';

CREATE TABLE IF NOT EXISTS group_source_records (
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

CREATE INDEX IF NOT EXISTS idx_group_source_records_group
    ON group_source_records (payment_group_id);

CREATE TABLE IF NOT EXISTS reconciliation_result_history (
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

CREATE TABLE IF NOT EXISTS failed_work (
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

CREATE INDEX IF NOT EXISTS idx_failed_work_status
    ON failed_work (status, created_at DESC);
