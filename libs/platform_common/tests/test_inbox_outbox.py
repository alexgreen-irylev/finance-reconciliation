"""Unit tests for transactional inbox and outbox helpers."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from platform_common.db.inbox import try_insert_inbox_event
from platform_common.db.outbox import OutboxPublisher, insert_outbox_event
from platform_common.envelope import EventEnvelope
from sqlalchemy.dialects import postgresql

_PG_DIALECT = postgresql.dialect()  # type: ignore[no-untyped-call]


class _FakeResult:
    def __init__(self, *, scalar: Any = None, rows: list[Any] | None = None) -> None:
        self._scalar = scalar
        self._rows = rows or []

    def scalar_one_or_none(self) -> Any:
        return self._scalar

    def all(self) -> list[Any]:
        return self._rows


class _FakePublisher:
    def __init__(self, *, fail_on_call: int | None = None) -> None:
        self.messages: list[tuple[str, bytes | None, bytes]] = []
        self._fail_on_call = fail_on_call
        self._calls = 0

    async def publish(
        self,
        *,
        topic: str,
        key: bytes | None,
        value: bytes,
        headers: list[tuple[str, bytes]] | None = None,
    ) -> None:
        self._calls += 1
        if self._fail_on_call is not None and self._calls == self._fail_on_call:
            raise RuntimeError("broker unavailable")
        self.messages.append((topic, key, value))


class _FakeSessionContext:
    def __init__(self, session: AsyncMock) -> None:
        self._session = session

    async def __aenter__(self) -> AsyncMock:
        return self._session

    async def __aexit__(self, *args: object) -> None:
        return None


class _FakeBeginContext:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *args: object) -> None:
        return None


def _make_session_factory(session: AsyncMock) -> MagicMock:
    session.begin = MagicMock(return_value=_FakeBeginContext())
    return MagicMock(return_value=_FakeSessionContext(session))


async def test_try_insert_inbox_event_returns_true_on_new_and_false_on_conflict() -> None:
    event_id = uuid4()
    session = AsyncMock()
    session.execute = AsyncMock(
        side_effect=[_FakeResult(scalar=event_id), _FakeResult(scalar=None)]
    )

    assert (
        await try_insert_inbox_event(
            session,
            event_id=event_id,
            topic="example-topic",
            partition=1,
            kafka_offset=42,
        )
        is True
    )
    assert (
        await try_insert_inbox_event(
            session,
            event_id=event_id,
            topic="example-topic",
            partition=1,
            kafka_offset=42,
        )
        is False
    )

    stmt = session.execute.call_args_list[0].args[0]
    compiled = str(stmt.compile(dialect=_PG_DIALECT))
    assert "ON CONFLICT (event_id) DO NOTHING" in compiled
    assert "RETURNING inbox_events.event_id" in compiled


async def test_insert_outbox_event_serializes_full_envelope() -> None:
    session = AsyncMock()
    envelope = EventEnvelope[dict[str, Any]](
        event_id=uuid4(),
        event_type="TEST_EVENT",
        schema_version=1,
        event_time=datetime(2026, 12, 27, 12, 0, tzinfo=UTC),
        correlation_id=uuid4(),
        producer="test-service",
        business_key="BK-1|2026-12-27",
        payload={"alpha": "beta"},
    )

    await insert_outbox_event(session, topic="test-topic", envelope=envelope)

    stmt = session.execute.call_args.args[0]
    params = stmt.compile(dialect=_PG_DIALECT).params
    assert params["event_id"] == envelope.event_id
    assert params["topic"] == "test-topic"
    assert params["message_key"] == "BK-1|2026-12-27"
    assert params["event_type"] == "TEST_EVENT"
    assert params["schema_version"] == 1
    assert params["correlation_id"] == envelope.correlation_id
    assert params["payload"] == envelope.model_dump(mode="json")


async def test_outbox_publisher_publishes_batch_with_skip_locked() -> None:
    row1 = SimpleNamespace(
        id=1,
        event_id=uuid4(),
        topic="topic-a",
        message_key="k1",
        event_type="EVT_1",
        schema_version=1,
        correlation_id=uuid4(),
        payload={"n": 1},
    )
    row2 = SimpleNamespace(
        id=2,
        event_id=uuid4(),
        topic="topic-b",
        message_key="k2",
        event_type="EVT_2",
        schema_version=1,
        correlation_id=uuid4(),
        payload={"n": 2},
    )
    session = AsyncMock()
    session.execute = AsyncMock(side_effect=[_FakeResult(rows=[row1, row2]), _FakeResult()])
    publisher = _FakePublisher()
    worker = OutboxPublisher(_make_session_factory(session), publisher, batch_size=50)

    count = await worker.publish_batch()
    assert count == 2
    assert [(t, k, json.loads(v.decode("utf-8"))) for t, k, v in publisher.messages] == [
        ("topic-a", b"k1", {"n": 1}),
        ("topic-b", b"k2", {"n": 2}),
    ]

    select_sql = str(session.execute.call_args_list[0].args[0].compile(dialect=_PG_DIALECT))
    assert "FOR UPDATE SKIP LOCKED" in select_sql
    update_sql = str(session.execute.call_args_list[1].args[0].compile(dialect=_PG_DIALECT))
    assert "UPDATE outbox_events SET published_at=" in update_sql


async def test_outbox_publisher_returns_zero_when_empty() -> None:
    session = AsyncMock()
    session.execute = AsyncMock(return_value=_FakeResult(rows=[]))
    publisher = _FakePublisher()
    worker = OutboxPublisher(_make_session_factory(session), publisher)

    assert await worker.publish_batch() == 0
    assert publisher.messages == []


async def test_outbox_publisher_marks_already_sent_rows_on_mid_batch_error() -> None:
    row1 = SimpleNamespace(
        id=10,
        event_id=uuid4(),
        topic="topic-a",
        message_key="k10",
        event_type="EVT_1",
        schema_version=1,
        correlation_id=uuid4(),
        payload={"n": 10},
    )
    row2 = SimpleNamespace(
        id=11,
        event_id=uuid4(),
        topic="topic-a",
        message_key="k11",
        event_type="EVT_2",
        schema_version=1,
        correlation_id=uuid4(),
        payload={"n": 11},
    )
    session = AsyncMock()
    session.execute = AsyncMock(side_effect=[_FakeResult(rows=[row1, row2]), _FakeResult()])
    publisher = _FakePublisher(fail_on_call=2)
    worker = OutboxPublisher(_make_session_factory(session), publisher)

    with pytest.raises(RuntimeError, match="broker unavailable"):
        await worker.publish_batch()

    assert len(publisher.messages) == 1
    assert session.execute.call_count == 2
    update_stmt = session.execute.call_args_list[1].args[0]
    compiled = update_stmt.compile(dialect=_PG_DIALECT)
    assert [10] in compiled.params.values()
