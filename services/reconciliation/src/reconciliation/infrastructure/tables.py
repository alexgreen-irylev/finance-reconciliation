"""SQLAlchemy Core table definitions matching `infra/postgres/init/03-reconciliation-db.sql`."""

from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    MetaData,
    Numeric,
    Table,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

METADATA = MetaData()

INBOX_EVENTS_TABLE = Table(
    "inbox_events",
    METADATA,
    Column("event_id", UUID(as_uuid=True), primary_key=True),
    Column("topic", Text, nullable=False),
    Column("partition", Integer, nullable=False),
    Column("kafka_offset", BigInteger, nullable=False),
    Column("processed_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

OUTBOX_EVENTS_TABLE = Table(
    "outbox_events",
    METADATA,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("event_id", UUID(as_uuid=True), nullable=False, unique=True),
    Column("topic", Text, nullable=False),
    Column("message_key", Text, nullable=False),
    Column("event_type", Text, nullable=False),
    Column("schema_version", Integer, nullable=False, server_default="1"),
    Column("correlation_id", UUID(as_uuid=True), nullable=False),
    Column("payload", JSONB, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("published_at", DateTime(timezone=True), nullable=True),
)

PAYMENT_GROUPS_TABLE = Table(
    "payment_groups",
    METADATA,
    Column("payment_group_id", UUID(as_uuid=True), primary_key=True),
    Column("common_payment_reference", Text, nullable=False),
    Column("reconciliation_period", Date, nullable=False),
    Column("current_result_type", Text, nullable=False),
    Column("result_version", Integer, nullable=False, server_default="1"),
    Column("rule_version", Text, nullable=False),
    Column("deadline_at", DateTime(timezone=True), nullable=False),
    Column("explanation", Text, nullable=False),
    Column("evaluated_at", DateTime(timezone=True), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    UniqueConstraint(
        "common_payment_reference",
        "reconciliation_period",
        name="uq_payment_group_key",
    ),
)

GROUP_SOURCE_RECORDS_TABLE = Table(
    "group_source_records",
    METADATA,
    Column("accepted_record_id", UUID(as_uuid=True), primary_key=True),
    Column(
        "payment_group_id",
        UUID(as_uuid=True),
        ForeignKey("payment_groups.payment_group_id"),
        nullable=False,
    ),
    Column("source_system", Text, nullable=False),
    Column("source_record_id", Text, nullable=False),
    Column("amount", Numeric(18, 2), nullable=False),
    Column("currency", Text, nullable=False),
    Column("occurrence_time", DateTime(timezone=True), nullable=False),
    Column("source_produced_time", DateTime(timezone=True), nullable=False),
    Column("receipt_time", DateTime(timezone=True), nullable=False),
    Column("added_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    UniqueConstraint(
        "source_system",
        "source_record_id",
        name="uq_group_source_identity",
    ),
)

RECONCILIATION_RESULT_HISTORY_TABLE = Table(
    "reconciliation_result_history",
    METADATA,
    Column("history_id", UUID(as_uuid=True), primary_key=True),
    Column(
        "payment_group_id",
        UUID(as_uuid=True),
        ForeignKey("payment_groups.payment_group_id"),
        nullable=False,
    ),
    Column("result_version", Integer, nullable=False),
    Column("result_type", Text, nullable=False),
    Column("trigger_reason", Text, nullable=False),
    Column("rule_version", Text, nullable=False),
    Column("explanation", Text, nullable=False),
    Column("evidence_snapshot", JSONB, nullable=False),
    Column("evaluated_at", DateTime(timezone=True), nullable=False),
    Column("correlation_id", UUID(as_uuid=True), nullable=False),
    UniqueConstraint(
        "payment_group_id",
        "result_version",
        name="uq_result_history_version",
    ),
)

FAILED_WORK_TABLE = Table(
    "failed_work",
    METADATA,
    Column("failed_work_id", UUID(as_uuid=True), primary_key=True),
    Column("source_topic", Text, nullable=False),
    Column("source_event_id", UUID(as_uuid=True), nullable=True),
    Column("message_key", Text, nullable=False),
    Column("common_payment_reference", Text, nullable=True),
    Column("reconciliation_period", Date, nullable=True),
    Column("status", Text, nullable=False),
    Column("is_retryable", Boolean, nullable=False),
    Column("failure_code", Text, nullable=False),
    Column("failure_reason", Text, nullable=False),
    Column("raw_event_payload", JSONB, nullable=False),
    Column("attempt_count", Integer, nullable=False, server_default="1"),
    Column("last_actor", Text, nullable=True),
    Column("correlation_id", UUID(as_uuid=True), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("completed_at", DateTime(timezone=True), nullable=True),
)
