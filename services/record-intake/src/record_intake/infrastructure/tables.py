"""SQLAlchemy Core table definitions matching infra/postgres/init/02-intake-db.sql."""

from __future__ import annotations

from platform_common.db.tables import build_inbox_table, build_outbox_table
from sqlalchemy import (
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Index,
    MetaData,
    Numeric,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB

metadata = MetaData()

inbox_events = build_inbox_table(metadata)
outbox_events = build_outbox_table(metadata)

accepted_source_records = Table(
    "accepted_source_records",
    metadata,
    Column("accepted_record_id", Uuid(as_uuid=True), primary_key=True),
    Column("source_system", Text, nullable=False),
    Column("source_record_id", Text, nullable=False),
    Column("common_payment_reference", Text, nullable=False),
    Column("reconciliation_period", Date, nullable=False),
    Column("amount", Numeric(18, 2), nullable=False),
    Column("currency", Text, nullable=False),
    Column("occurrence_time", DateTime(timezone=True), nullable=False),
    Column("source_produced_time", DateTime(timezone=True), nullable=False),
    Column("receipt_time", DateTime(timezone=True), nullable=False),
    Column("canonical_payload_hash", Text, nullable=False),
    Column("correlation_id", Uuid(as_uuid=True), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    CheckConstraint("source_system IN ('PPS', 'OMS')", name="ck_accepted_source_system"),
    CheckConstraint("amount > 0", name="ck_accepted_amount_positive"),
    CheckConstraint("currency = 'RUB'", name="ck_accepted_currency_rub"),
    UniqueConstraint("source_system", "source_record_id", name="uq_accepted_source_identity"),
)

intake_outcomes = Table(
    "intake_outcomes",
    metadata,
    Column("outcome_id", Uuid(as_uuid=True), primary_key=True),
    Column("source_event_id", Uuid(as_uuid=True), nullable=True),
    Column("source_system", Text, nullable=True),
    Column("source_record_id", Text, nullable=True),
    Column("common_payment_reference", Text, nullable=True),
    Column("reconciliation_period", Date, nullable=True),
    Column("outcome", Text, nullable=False),
    Column("reason_code", Text, nullable=True),
    Column("reason_message", Text, nullable=True),
    Column("raw_payload", JSONB, nullable=False),
    Column("receipt_time", DateTime(timezone=True), nullable=False),
    Column("correlation_id", Uuid(as_uuid=True), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    CheckConstraint(
        "outcome IN ('ACCEPTED', 'REJECTED_INVALID', 'REJECTED_UNSUPPORTED_SOURCE', "
        "'REDELIVERED_IDENTICAL', 'REJECTED_CONFLICT', 'FAILED')",
        name="ck_intake_outcomes_outcome",
    ),
)

Index(
    "idx_intake_outcomes_source",
    intake_outcomes.c.source_system,
    intake_outcomes.c.source_record_id,
    intake_outcomes.c.receipt_time.desc(),
)

Index(
    "idx_intake_outcomes_ref",
    intake_outcomes.c.common_payment_reference,
    intake_outcomes.c.receipt_time.desc(),
    postgresql_where=intake_outcomes.c.common_payment_reference.is_not(None),
)
