"""Transactional inbox helper for idempotent Kafka message processing."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import Table
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from platform_common.db.tables import INBOX_EVENTS_TABLE


async def try_insert_inbox_event(
    session: AsyncSession,
    *,
    event_id: UUID,
    topic: str,
    partition: int,
    kafka_offset: int,
    table: Table = INBOX_EVENTS_TABLE,
) -> bool:
    """Atomically claim an event_id in `inbox_events`.

    Returns True if this event_id was newly inserted, or False if it already existed.
    Must be called inside the same database transaction as the business mutation.
    """
    stmt = (
        pg_insert(table)
        .values(
            event_id=event_id,
            topic=topic,
            partition=partition,
            kafka_offset=kafka_offset,
        )
        .on_conflict_do_nothing(index_elements=[table.c.event_id])
        .returning(table.c.event_id)
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none() is not None
