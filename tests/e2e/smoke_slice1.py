"""Live E2E smoke test for Vertical Slice 1: Record Intake -> Kafka -> Reconciliation.

Runs against real PostgreSQL (`intake_db`, `reconciliation_db`) and real Kafka
(`KAFKA_BOOTSTRAP_SERVERS`, default `192.168.56.50:9092`) using a unique run prefix
and isolated consumer group IDs, then cleans up all synthetic database rows.
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from aiokafka import AIOKafkaConsumer
from platform_common.db import (
    OutboxPublisher,
    create_async_engine_from_url,
    create_session_factory,
)
from platform_common.kafka import DltPublisher, KafkaConsumerRunner, KafkaProducerWrapper
from pydantic_settings import BaseSettings, SettingsConfigDict
from reconciliation.application.service import ReconciliationService
from reconciliation.domain.models import ResultType
from reconciliation.infrastructure.tables import (
    FAILED_WORK_TABLE,
    GROUP_SOURCE_RECORDS_TABLE,
    PAYMENT_GROUPS_TABLE,
    RECONCILIATION_RESULT_HISTORY_TABLE,
)
from reconciliation.infrastructure.tables import INBOX_EVENTS_TABLE as RECON_INBOX_TABLE
from reconciliation.infrastructure.tables import OUTBOX_EVENTS_TABLE as RECON_OUTBOX_TABLE
from record_intake.application.processor import RecordIntakeProcessor
from record_intake.infrastructure.tables import (
    accepted_source_records as ACCEPTED_SOURCE_RECORDS_TABLE,
)
from record_intake.infrastructure.tables import inbox_events as INTAKE_INBOX_TABLE
from record_intake.infrastructure.tables import intake_outcomes as INTAKE_OUTCOMES_TABLE
from record_intake.infrastructure.tables import outbox_events as INTAKE_OUTBOX_TABLE
from sqlalchemy import delete, select


class SmokeSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    intake_db_url: str
    reconciliation_db_url: str
    kafka_bootstrap_servers: str = "192.168.56.50:9092"


def _make_record(
    *,
    source_system: str,
    source_record_id: str,
    common_payment_reference: str,
    amount: str,
    occurrence_time: str = "2026-12-27T14:29:50+03:00",
    source_produced_time: str = "2026-12-27T14:29:52+03:00",
    currency: str = "RUB",
) -> dict[str, Any]:
    return {
        "event_id": str(uuid4()),
        "schema_version": 1,
        "correlation_id": str(uuid4()),
        "source_system": source_system,
        "source_record_id": source_record_id,
        "common_payment_reference": common_payment_reference,
        "amount": amount,
        "currency": currency,
        "occurrence_time": occurrence_time,
        "source_produced_time": source_produced_time,
    }


async def _run_smoke() -> None:
    settings = SmokeSettings()  # type: ignore[call-arg]
    run_id = uuid4().hex[:8]
    prefix = f"SMOKE-{run_id}"
    period = "2026-12-27"
    early_period = "2020-01-10"
    early_occ = "2020-01-10T10:00:00+03:00"
    early_prod = "2020-01-10T10:00:02+03:00"

    intake_engine = create_async_engine_from_url(settings.intake_db_url)
    recon_engine = create_async_engine_from_url(settings.reconciliation_db_url)
    intake_sf = create_session_factory(intake_engine)
    recon_sf = create_session_factory(recon_engine)

    producer = KafkaProducerWrapper(settings.kafka_bootstrap_servers, client_id=f"smoke-{run_id}")
    await producer.start()

    intake_processor = RecordIntakeProcessor(intake_sf)
    recon_service = ReconciliationService(recon_sf, dlt_publisher=DltPublisher(producer))

    intake_outbox = OutboxPublisher(
        intake_sf,
        producer,
        batch_size=100,
        poll_interval_seconds=0.1,
        table=INTAKE_OUTBOX_TABLE,
    )
    recon_outbox = OutboxPublisher(
        recon_sf,
        producer,
        batch_size=100,
        poll_interval_seconds=0.1,
        table=RECON_OUTBOX_TABLE,
    )

    stop_event = asyncio.Event()
    intake_consumer = KafkaConsumerRunner(
        topics=["source-payment-records"],
        bootstrap_servers=settings.kafka_bootstrap_servers,
        group_id=f"smoke-intake-{run_id}",
        handler=intake_processor.process_message,
        auto_offset_reset="latest",
    )
    recon_consumer = KafkaConsumerRunner(
        topics=["accepted-source-records"],
        bootstrap_servers=settings.kafka_bootstrap_servers,
        group_id=f"smoke-recon-{run_id}",
        handler=recon_service.process_accepted_record_message,
        on_exhausted=recon_service.handle_exhausted_message,
        auto_offset_reset="latest",
    )
    observer = AIOKafkaConsumer(
        "record-intake-outcomes",
        "accepted-source-records",
        "reconciliation-results",
        bootstrap_servers=settings.kafka_bootstrap_servers,
        group_id=f"smoke-obs-{run_id}",
        enable_auto_commit=False,
        auto_offset_reset="latest",
    )

    await intake_consumer.start()
    await recon_consumer.start()
    await observer.start()

    # Give consumer group coordinators a moment to finish initial assignment
    await asyncio.sleep(1.5)

    tasks = [
        asyncio.create_task(intake_consumer.run(stop_event)),
        asyncio.create_task(recon_consumer.run(stop_event)),
        asyncio.create_task(intake_outbox.run(stop_event)),
        asyncio.create_task(recon_outbox.run(stop_event)),
    ]

    ref_matched = f"{prefix}-MATCH"
    ref_mismatch = f"{prefix}-MISMATCH"
    ref_dup = f"{prefix}-DUP"
    ref_late = f"{prefix}-LATE"

    pps_dup_1 = _make_record(
        source_system="PPS",
        source_record_id=f"{prefix}-pps-d1",
        common_payment_reference=ref_dup,
        amount="300.00",
    )
    pps_dup_2 = _make_record(
        source_system="PPS",
        source_record_id=f"{prefix}-pps-d2",
        common_payment_reference=ref_dup,
        amount="300.00",
    )
    pps_match = _make_record(
        source_system="PPS",
        source_record_id=f"{prefix}-pps-m1",
        common_payment_reference=ref_matched,
        amount="1500.00",
    )
    oms_match = _make_record(
        source_system="OMS",
        source_record_id=f"{prefix}-oms-m1",
        common_payment_reference=ref_matched,
        amount="1500.00",
    )
    pps_mismatch = _make_record(
        source_system="PPS",
        source_record_id=f"{prefix}-pps-mm1",
        common_payment_reference=ref_mismatch,
        amount="1500.00",
    )
    oms_mismatch = _make_record(
        source_system="OMS",
        source_record_id=f"{prefix}-oms-mm1",
        common_payment_reference=ref_mismatch,
        amount="1450.00",
    )
    pps_match_redelivery = dict(pps_match, event_id=str(uuid4()), correlation_id=str(uuid4()))
    pps_match_conflict = dict(
        pps_match,
        event_id=str(uuid4()),
        correlation_id=str(uuid4()),
        amount="9999.00",
    )
    bad_record = _make_record(
        source_system="PPS",
        source_record_id=f"{prefix}-pps-bad",
        common_payment_reference=f"{prefix}-BAD",
        amount="-10.00",
    )
    pps_late = _make_record(
        source_system="PPS",
        source_record_id=f"{prefix}-pps-l1",
        common_payment_reference=ref_late,
        amount="750.00",
        occurrence_time=early_occ,
        source_produced_time=early_prod,
    )
    oms_late = _make_record(
        source_system="OMS",
        source_record_id=f"{prefix}-oms-l1",
        common_payment_reference=ref_late,
        amount="750.00",
        occurrence_time=early_occ,
        source_produced_time=early_prod,
    )

    all_refs = [ref_matched, ref_mismatch, ref_dup, ref_late, f"{prefix}-BAD"]
    initial_messages = [
        pps_match,
        oms_match,
        pps_mismatch,
        oms_mismatch,
        pps_dup_1,
        pps_dup_2,
        pps_match_redelivery,
        pps_match_conflict,
        bad_record,
        pps_late,
    ]
    event_ids = [m["event_id"] for m in [*initial_messages, oms_late]]

    try:
        for msg in initial_messages:
            key = f"{msg['source_system']}:{msg['source_record_id']}".encode()
            await producer.publish(
                topic="source-payment-records",
                key=key,
                value=json.dumps(msg).encode("utf-8"),
            )

        # Wait for all initial groups to settle in reconciliation_db
        for _ in range(40):
            async with recon_sf() as session:
                rows = (
                    await session.execute(
                        select(
                            PAYMENT_GROUPS_TABLE.c.common_payment_reference,
                            PAYMENT_GROUPS_TABLE.c.current_result_type,
                        ).where(PAYMENT_GROUPS_TABLE.c.common_payment_reference.in_(all_refs))
                    )
                ).all()
                by_ref = {r.common_payment_reference: r.current_result_type for r in rows}
            if len(by_ref) == 4:
                break
            await asyncio.sleep(0.25)
        else:
            raise AssertionError(f"Timed out waiting for initial reconciliation groups: {by_ref}")

        assert by_ref[ref_matched] == ResultType.MATCHED.value, by_ref
        assert by_ref[ref_mismatch] == ResultType.AMOUNT_MISMATCH.value, by_ref
        assert by_ref[ref_dup] == ResultType.DUPLICATE.value, by_ref
        # 2020-01-10 deadline is already in the past, so Reconciliation classifies it as MISSING
        assert by_ref[ref_late] == ResultType.MISSING.value, by_ref

        # Now publish late matching OMS record -> recalculates MISSING -> MATCHED (v2)
        await producer.publish(
            topic="source-payment-records",
            key=f"{oms_late['source_system']}:{oms_late['source_record_id']}".encode(),
            value=json.dumps(oms_late).encode("utf-8"),
        )
        for _ in range(40):
            async with recon_sf() as session:
                row = (
                    await session.execute(
                        select(
                            PAYMENT_GROUPS_TABLE.c.current_result_type,
                            PAYMENT_GROUPS_TABLE.c.result_version,
                        ).where(PAYMENT_GROUPS_TABLE.c.common_payment_reference == ref_late)
                    )
                ).one()
            if row.current_result_type == ResultType.MATCHED.value:
                break
            await asyncio.sleep(0.25)
        else:
            raise AssertionError(f"Timed out waiting for late OMS MATCHED: {row}")

        assert row.result_version == 2, row

        # Check intake_outcomes for redelivery, conflict, and invalid record
        async with intake_sf() as session:
            outcomes = (
                (
                    await session.execute(
                        select(INTAKE_OUTCOMES_TABLE.c.outcome).where(
                            INTAKE_OUTCOMES_TABLE.c.common_payment_reference.in_(all_refs)
                        )
                    )
                )
                .scalars()
                .all()
            )
        assert "REDELIVERED_IDENTICAL" in outcomes, outcomes
        assert "REJECTED_CONFLICT" in outcomes, outcomes
        assert "REJECTED_INVALID" in outcomes, outcomes

        # Collect emitted Kafka events on the 3 output topics for this run
        seen_topics: dict[str, int] = {
            "record-intake-outcomes": 0,
            "accepted-source-records": 0,
            "reconciliation-results": 0,
        }
        for _ in range(20):
            records = await observer.getmany(timeout_ms=300, max_records=200)
            for tp, batch in records.items():
                for rec in batch:
                    if rec.value and prefix.encode("utf-8") in rec.value:
                        seen_topics[tp.topic] += 1
            if all(v > 0 for v in seen_topics.values()):
                break

        assert all(v > 0 for v in seen_topics.values()), seen_topics

        print(f"SMOKE_OK run_id={run_id} period={period}/{early_period}")
        print(f"  recon_groups: {by_ref} | late_final=MATCHED(v2)")
        print(f"  intake_outcomes_count: {len(outcomes)}")
        print(f"  kafka_events_observed: {seen_topics}")
    finally:
        stop_event.set()
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await observer.stop()
        await intake_consumer.stop()
        await recon_consumer.stop()
        await producer.stop()

        # Clean up synthetic DB rows so local databases remain tidy
        async with recon_sf() as session, session.begin():
            group_ids = (
                (
                    await session.execute(
                        select(PAYMENT_GROUPS_TABLE.c.payment_group_id).where(
                            PAYMENT_GROUPS_TABLE.c.common_payment_reference.in_(all_refs)
                        )
                    )
                )
                .scalars()
                .all()
            )
            if group_ids:
                await session.execute(
                    delete(RECONCILIATION_RESULT_HISTORY_TABLE).where(
                        RECONCILIATION_RESULT_HISTORY_TABLE.c.payment_group_id.in_(group_ids)
                    )
                )
                await session.execute(
                    delete(GROUP_SOURCE_RECORDS_TABLE).where(
                        GROUP_SOURCE_RECORDS_TABLE.c.payment_group_id.in_(group_ids)
                    )
                )
                await session.execute(
                    delete(PAYMENT_GROUPS_TABLE).where(
                        PAYMENT_GROUPS_TABLE.c.payment_group_id.in_(group_ids)
                    )
                )
            await session.execute(
                delete(FAILED_WORK_TABLE).where(
                    FAILED_WORK_TABLE.c.common_payment_reference.in_(all_refs)
                )
            )
            await session.execute(
                delete(RECON_OUTBOX_TABLE).where(
                    RECON_OUTBOX_TABLE.c.message_key.like(f"{prefix}%")
                )
            )
            await session.execute(
                delete(RECON_INBOX_TABLE).where(
                    RECON_INBOX_TABLE.c.topic == "accepted-source-records"
                )
            )

        async with intake_sf() as session, session.begin():
            await session.execute(
                delete(INTAKE_OUTCOMES_TABLE).where(
                    INTAKE_OUTCOMES_TABLE.c.common_payment_reference.in_(all_refs)
                )
            )
            await session.execute(
                delete(ACCEPTED_SOURCE_RECORDS_TABLE).where(
                    ACCEPTED_SOURCE_RECORDS_TABLE.c.common_payment_reference.in_(all_refs)
                )
            )
            await session.execute(
                delete(INTAKE_OUTBOX_TABLE).where(
                    INTAKE_OUTBOX_TABLE.c.message_key.like(f"%{prefix}%")
                )
            )
            await session.execute(
                delete(INTAKE_INBOX_TABLE).where(INTAKE_INBOX_TABLE.c.event_id.in_(event_ids))
            )

        await intake_engine.dispose()
        await recon_engine.dispose()


if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(_run_smoke())
