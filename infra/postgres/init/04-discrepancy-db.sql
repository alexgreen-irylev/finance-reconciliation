-- Target database: discrepancy_db
-- Matches docs/04-schemas/database-schemas.md (Sections 2 & 5).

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

CREATE TABLE IF NOT EXISTS discrepancies (
    discrepancy_id              UUID        PRIMARY KEY,
    common_payment_reference    TEXT        NOT NULL,
    reconciliation_period       DATE        NOT NULL,
    is_active                   BOOLEAN     NOT NULL DEFAULT true,
    investigation_status        TEXT        NOT NULL CHECK (investigation_status IN (
                                   'OPEN', 'IN_REVIEW', 'RESOLVED', 'REOPENED'
                                )),
    current_result_type         TEXT        NOT NULL CHECK (current_result_type IN (
                                   'MISSING', 'AMOUNT_MISMATCH', 'DUPLICATE', 'MATCHED'
                                )),
    latest_result_version       INTEGER     NOT NULL CHECK (latest_result_version >= 1),
    version                     INTEGER     NOT NULL DEFAULT 1 CHECK (version >= 1),
    current_resolution_category TEXT        NULL CHECK (current_resolution_category IN (
                                   'SOURCE_SYSTEM_ERROR', 'PROVIDER_DELAY', 'DUPLICATE_CONFIRMED',
                                   'MANUAL_ADJUSTMENT', 'FALSE_POSITIVE', 'OTHER'
                                )),
    current_resolution_comment  TEXT        NULL,
    resolved_by                 TEXT        NULL,
    resolved_at                 TIMESTAMPTZ NULL,
    opened_at                   TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at                  TIMESTAMPTZ NOT NULL DEFAULT now(),

    CONSTRAINT uq_discrepancy_group UNIQUE (common_payment_reference, reconciliation_period)
);

CREATE TABLE IF NOT EXISTS discrepancy_history (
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

CREATE TABLE IF NOT EXISTS http_idempotency_keys (
    idempotency_key TEXT        PRIMARY KEY,
    actor           TEXT        NOT NULL,
    endpoint        TEXT        NOT NULL,
    request_hash    TEXT        NOT NULL,
    status          TEXT        NOT NULL CHECK (status IN ('IN_PROGRESS', 'COMPLETED')),
    response_status INTEGER     NULL,
    response_body   JSONB       NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at      TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_http_idempotency_expires
    ON http_idempotency_keys (expires_at);
