-- Target database: audit_db
-- Matches docs/04-schemas/database-schemas.md (Section 7).

CREATE TABLE IF NOT EXISTS audit_events (
    event_id       UUID        PRIMARY KEY,
    topic          TEXT        NOT NULL,
    event_type     TEXT        NOT NULL,
    schema_version INTEGER     NOT NULL,
    business_key   TEXT        NOT NULL,
    subject_type   TEXT        NOT NULL CHECK (subject_type IN (
                      'SOURCE_RECORD', 'PAYMENT_GROUP', 'DISCREPANCY', 'FAILED_WORK'
                   )),
    subject_id     TEXT        NOT NULL,
    actor          TEXT        NOT NULL,
    producer       TEXT        NOT NULL,
    correlation_id UUID        NOT NULL,
    event_time     TIMESTAMPTZ NOT NULL,
    ingested_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    payload        JSONB       NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_audit_business_key_time
    ON audit_events (business_key, event_time ASC);

CREATE INDEX IF NOT EXISTS idx_audit_correlation_time
    ON audit_events (correlation_id, event_time ASC);

CREATE INDEX IF NOT EXISTS idx_audit_event_time
    ON audit_events (event_time DESC);
