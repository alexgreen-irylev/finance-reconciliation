-- Target database: intake_db
-- Matches docs/04-schemas/database-schemas.md (Sections 2 & 3).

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

CREATE TABLE IF NOT EXISTS accepted_source_records (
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
    canonical_payload_hash   TEXT           NOT NULL,
    correlation_id           UUID           NOT NULL,
    created_at               TIMESTAMPTZ    NOT NULL DEFAULT now(),

    CONSTRAINT uq_accepted_source_identity UNIQUE (source_system, source_record_id)
);

CREATE TABLE IF NOT EXISTS intake_outcomes (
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

CREATE INDEX IF NOT EXISTS idx_intake_outcomes_source
    ON intake_outcomes (source_system, source_record_id, receipt_time DESC);

CREATE INDEX IF NOT EXISTS idx_intake_outcomes_ref
    ON intake_outcomes (common_payment_reference, receipt_time DESC)
    WHERE common_payment_reference IS NOT NULL;
