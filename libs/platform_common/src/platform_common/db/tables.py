"""SQLAlchemy Core table definitions for transactional inbox and outbox tables.

Matches docs/04-schemas/database-schemas.md Section 2.
"""

from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    Index,
    Integer,
    MetaData,
    Table,
    Text,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB

DEFAULT_METADATA = MetaData()


def build_inbox_table(metadata: MetaData) -> Table:
    """Define the standard `inbox_events` table on the given MetaData."""
    return Table(
        "inbox_events",
        metadata,
        Column("event_id", Uuid(as_uuid=True), primary_key=True),
        Column("topic", Text, nullable=False),
        Column("partition", Integer, nullable=False),
        Column("kafka_offset", BigInteger, nullable=False),
        Column("processed_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    )


def build_outbox_table(metadata: MetaData) -> Table:
    """Define the standard `outbox_events` table on the given MetaData."""
    table = Table(
        "outbox_events",
        metadata,
        Column("id", BigInteger, primary_key=True, autoincrement=True),
        Column("event_id", Uuid(as_uuid=True), nullable=False, unique=True),
        Column("topic", Text, nullable=False),
        Column("message_key", Text, nullable=False),
        Column("event_type", Text, nullable=False),
        Column("schema_version", Integer, nullable=False, server_default=text("1")),
        Column("correlation_id", Uuid(as_uuid=True), nullable=False),
        Column("payload", JSONB, nullable=False),
        Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
        Column("published_at", DateTime(timezone=True), nullable=True),
    )
    Index(
        "idx_outbox_unpublished",
        table.c.id,
        postgresql_where=table.c.published_at.is_(None),
    )
    return table


INBOX_EVENTS_TABLE = build_inbox_table(DEFAULT_METADATA)
OUTBOX_EVENTS_TABLE = build_outbox_table(DEFAULT_METADATA)
