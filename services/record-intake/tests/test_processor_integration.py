"""Integration tests for RecordIntakeProcessor against real PostgreSQL `intake_db`."""

from __future__ import annotations

import json
import os
from uuid import UUID, uuid4

import pytest
from dotenv import load_dotenv
from platform_common.db.engine import create_async_engine_from_url, create_session_factory
from platform_common.kafka.consumer import ConsumedMessage
from record_intake.application.processor import (
    ACCEPTED_RECORDS_TOPIC,
    OUTCOMES_TOPIC,
    RecordIntakeProcessor,
)
from record_intake.infrastructure.tables import (
    accepted_source_records,
    inbox_events,
    intake_outcomes,
    outbox_events,
)
from sqlalchemy import delete, select

load_dotenv()

INTAKE_DB_URL = os.getenv("INTAKE_DB_URL")

pytestmark = pytest.mark.skipif(
    not INTAKE_DB_URL,
    reason="INTAKE_DB_URL not configured in environment/.env",
)


def _make_message(
    payload: dict[str, object] | bytes,
    *,
    topic: str = "source-payment-records",
    partition: int = 0,
    offset: int = 1,
) -> ConsumedMessage:
    raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
    return ConsumedMessage(
        topic=topic,
        partition=partition,
        offset=offset,
        key=None,
        value=raw,
    )


async def test_processor_end_to_end_outcomes() -> None:
    assert INTAKE_DB_URL is not None
    engine = create_async_engine_from_url(INTAKE_DB_URL)
    session_factory = create_session_factory(engine)
    processor = RecordIntakeProcessor(session_factory)

    tag = uuid4().hex[:10]
    corr_id = uuid4()
    ev_new = uuid4()
    ev_identical = uuid4()
    ev_conflict = uuid4()
    ev_invalid = uuid4()
    ev_unsupported = uuid4()
    src_id = f"test-src-{tag}"
    pay_ref = f"TEST-PAY-{tag}"
    bad_src_id = f"test-bad-{tag}"
    unsup_src_id = f"test-unsup-{tag}"

    tracked_event_ids: list[UUID] = [
        ev_new,
        ev_identical,
        ev_conflict,
        ev_invalid,
        ev_unsupported,
    ]
    tracked_source_ids = [src_id, bad_src_id, unsup_src_id]

    try:
        # 1. New valid record
        base_payload: dict[str, object] = {
            "event_id": str(ev_new),
            "schema_version": 1,
            "correlation_id": str(corr_id),
            "source_system": "PPS",
            "source_record_id": src_id,
            "common_payment_reference": pay_ref,
            "amount": "1500.00",
            "currency": "RUB",
            "occurrence_time": "2026-12-27T14:29:50+03:00",
            "source_produced_time": "2026-12-27T14:29:52+03:00",
        }
        await processor.process_message(_make_message(base_payload, offset=101))

        # 2. Duplicate Kafka event_id -> skipped by inbox_events
        await processor.process_message(_make_message(base_payload, offset=102))

        # 3. Identical payload with new event_id -> REDELIVERED_IDENTICAL (1 outbox event)
        identical_payload = {**base_payload, "event_id": str(ev_identical)}
        await processor.process_message(_make_message(identical_payload, offset=103))

        # 4. Conflicting payload with same identity -> REJECTED_CONFLICT (accepted unchanged)
        conflict_payload = {
            **base_payload,
            "event_id": str(ev_conflict),
            "amount": "2500.00",
        }
        await processor.process_message(_make_message(conflict_payload, offset=104))

        # 5. Invalid amount -> REJECTED_INVALID
        invalid_payload = {
            **base_payload,
            "event_id": str(ev_invalid),
            "source_record_id": bad_src_id,
            "amount": "-5.00",
        }
        await processor.process_message(_make_message(invalid_payload, offset=105))

        # 6. Unsupported source -> REJECTED_UNSUPPORTED_SOURCE
        unsupported_payload = {
            **base_payload,
            "event_id": str(ev_unsupported),
            "source_system": "ERP",
            "source_record_id": unsup_src_id,
        }
        await processor.process_message(_make_message(unsupported_payload, offset=106))

        async with session_factory() as session:
            # Verify accepted record exists with original amount (not mutated by conflict)
            accepted_rows = (
                await session.execute(
                    select(accepted_source_records).where(
                        accepted_source_records.c.source_record_id == src_id
                    )
                )
            ).all()
            assert len(accepted_rows) == 1
            assert str(accepted_rows[0].amount) == "1500.00"

            # Verify outcomes recorded for each distinct event_id
            outcome_rows = (
                await session.execute(
                    select(intake_outcomes).where(
                        intake_outcomes.c.source_event_id.in_(tracked_event_ids)
                    )
                )
            ).all()
            outcomes_by_ev = {row.source_event_id: row.outcome for row in outcome_rows}
            assert outcomes_by_ev == {
                ev_new: "ACCEPTED",
                ev_identical: "REDELIVERED_IDENTICAL",
                ev_conflict: "REJECTED_CONFLICT",
                ev_invalid: "REJECTED_INVALID",
                ev_unsupported: "REJECTED_UNSUPPORTED_SOURCE",
            }

            # Verify outbox events
            outbox_rows = (
                await session.execute(
                    select(outbox_events).where(outbox_events.c.correlation_id == corr_id)
                )
            ).all()
            accepted_outbox = [r for r in outbox_rows if r.topic == ACCEPTED_RECORDS_TOPIC]
            outcomes_outbox = [r for r in outbox_rows if r.topic == OUTCOMES_TOPIC]
            assert len(accepted_outbox) == 1
            assert accepted_outbox[0].event_type == "SOURCE_RECORD_ACCEPTED"
            assert len(outcomes_outbox) == 5
    finally:
        async with session_factory() as session, session.begin():
            await session.execute(
                delete(outbox_events).where(outbox_events.c.correlation_id == corr_id)
            )
            await session.execute(
                delete(intake_outcomes).where(
                    intake_outcomes.c.source_record_id.in_(tracked_source_ids)
                )
            )
            await session.execute(
                delete(accepted_source_records).where(
                    accepted_source_records.c.source_record_id.in_(tracked_source_ids)
                )
            )
            await session.execute(
                delete(inbox_events).where(inbox_events.c.event_id.in_(tracked_event_ids))
            )
        await engine.dispose()
