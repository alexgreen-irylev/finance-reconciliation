"""Transactional outbox insert helper and SKIP LOCKED background publisher."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import Table, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from platform_common.db.tables import OUTBOX_EVENTS_TABLE
from platform_common.envelope import EventEnvelope
from platform_common.types import utc_now


class OutboxMessagePublisher(Protocol):
    """Minimal publish protocol used by OutboxPublisher."""

    async def publish(
        self,
        *,
        topic: str,
        key: bytes | None,
        value: bytes,
        headers: list[tuple[str, bytes]] | None = None,
    ) -> None: ...


@dataclass(frozen=True, slots=True)
class OutboxRecord:
    """In-memory representation of a claimed `outbox_events` row."""

    id: int
    event_id: UUID
    topic: str
    message_key: str
    event_type: str
    schema_version: int
    correlation_id: UUID
    payload: dict[str, Any]


async def insert_outbox_event(
    session: AsyncSession,
    *,
    topic: str,
    envelope: EventEnvelope[Any],
    table: Table = OUTBOX_EVENTS_TABLE,
) -> None:
    """Insert an outgoing event envelope into `outbox_events` in the active transaction."""
    stmt = table.insert().values(
        event_id=envelope.event_id,
        topic=topic,
        message_key=envelope.business_key,
        event_type=envelope.event_type,
        schema_version=envelope.schema_version,
        correlation_id=envelope.correlation_id,
        payload=envelope.model_dump(mode="json"),
    )
    await session.execute(stmt)


class OutboxPublisher:
    """Polls unpublished `outbox_events` using `FOR UPDATE SKIP LOCKED` and publishes them."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        publisher: OutboxMessagePublisher,
        *,
        batch_size: int = 100,
        poll_interval_seconds: float = 0.2,
        table: Table = OUTBOX_EVENTS_TABLE,
    ) -> None:
        self._session_factory = session_factory
        self._publisher = publisher
        self._batch_size = batch_size
        self._poll_interval_seconds = poll_interval_seconds
        self._table = table

    async def publish_batch(self) -> int:
        """Claim and publish up to `batch_size` unpublished outbox rows.

        If publishing fails mid-batch, rows already sent are still marked published
        before re-raising the error.
        """
        async with self._session_factory() as session, session.begin():
            stmt = (
                select(
                    self._table.c.id,
                    self._table.c.event_id,
                    self._table.c.topic,
                    self._table.c.message_key,
                    self._table.c.event_type,
                    self._table.c.schema_version,
                    self._table.c.correlation_id,
                    self._table.c.payload,
                )
                .where(self._table.c.published_at.is_(None))
                .order_by(self._table.c.id.asc())
                .limit(self._batch_size)
                .with_for_update(skip_locked=True)
            )
            result = await session.execute(stmt)
            rows = result.all()
            if not rows:
                return 0

            published_ids: list[int] = []
            publish_error: Exception | None = None
            for row in rows:
                raw_payload = json.dumps(row.payload, separators=(",", ":")).encode("utf-8")
                try:
                    await self._publisher.publish(
                        topic=row.topic,
                        key=row.message_key.encode("utf-8"),
                        value=raw_payload,
                    )
                    published_ids.append(row.id)
                except Exception as exc:
                    publish_error = exc
                    break

            if published_ids:
                await session.execute(
                    update(self._table)
                    .where(self._table.c.id.in_(published_ids))
                    .values(published_at=utc_now())
                )

        if publish_error is not None:
            raise publish_error

        return len(published_ids)

    async def run(self, stop_event: asyncio.Event) -> None:
        """Continuously drain unpublished outbox rows until `stop_event` is set."""
        while not stop_event.is_set():
            published = await self.publish_batch()
            if published == 0:
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=self._poll_interval_seconds)
                except TimeoutError:
                    continue
