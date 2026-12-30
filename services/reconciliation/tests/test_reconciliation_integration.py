"""Integration tests for Reconciliation Service against real `reconciliation_db`."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import jwt
import pytest
from httpx import ASGITransport, AsyncClient
from platform_common.db.engine import create_async_engine_from_url, create_session_factory
from platform_common.kafka.consumer import ConsumedMessage, NonRetryableError
from platform_common.kafka.dlt import DltPublisher
from prometheus_client import CollectorRegistry
from reconciliation.api.app import create_app
from reconciliation.application.schemas import ACCEPTED_SOURCE_RECORDS_TOPIC
from reconciliation.application.service import DeadlineWorker, ReconciliationService
from reconciliation.config import ReconciliationSettings
from reconciliation.domain.models import FailedWorkStatus, ResultType
from reconciliation.infrastructure.tables import (
    FAILED_WORK_TABLE,
    GROUP_SOURCE_RECORDS_TABLE,
    INBOX_EVENTS_TABLE,
    OUTBOX_EVENTS_TABLE,
    PAYMENT_GROUPS_TABLE,
    RECONCILIATION_RESULT_HISTORY_TABLE,
)
from sqlalchemy import delete, select

MSK = ZoneInfo("Europe/Moscow")
JWT_SECRET = "test-jwt-secret-key-for-unit-tests-only"


@dataclass
class FakeKafkaPublisher:
    published: list[tuple[str, bytes | None, bytes, list[tuple[str, bytes]] | None]] = field(
        default_factory=list
    )

    async def publish(
        self,
        *,
        topic: str,
        key: bytes | None,
        value: bytes,
        headers: list[tuple[str, bytes]] | None = None,
    ) -> None:
        self.published.append((topic, key, value, headers))


def _make_accepted_message(
    *,
    ref: str,
    period: date,
    source_system: str,
    source_record_id: str,
    amount: str = "1500.00",
    event_id: UUID | None = None,
    correlation_id: UUID | None = None,
    offset: int = 1,
) -> ConsumedMessage:
    eid = event_id or uuid4()
    cid = correlation_id or uuid4()
    now = datetime(2026, 12, 27, 14, 30, 0, tzinfo=MSK)
    envelope = {
        "event_id": str(eid),
        "event_type": "SOURCE_RECORD_ACCEPTED",
        "schema_version": 1,
        "event_time": now.isoformat(),
        "correlation_id": str(cid),
        "producer": "record-intake-service",
        "business_key": f"{ref}|{period.isoformat()}",
        "payload": {
            "accepted_record_id": str(uuid4()),
            "source_system": source_system,
            "source_record_id": source_record_id,
            "common_payment_reference": ref,
            "reconciliation_period": period.isoformat(),
            "amount": amount,
            "currency": "RUB",
            "occurrence_time": now.isoformat(),
            "source_produced_time": now.isoformat(),
            "receipt_time": now.isoformat(),
        },
    }
    return ConsumedMessage(
        topic=ACCEPTED_SOURCE_RECORDS_TOPIC,
        partition=0,
        offset=offset,
        key=f"{ref}|{period.isoformat()}".encode(),
        value=json.dumps(envelope).encode("utf-8"),
    )


def _token(username: str, roles: list[str]) -> str:
    return jwt.encode({"sub": username, "roles": roles}, JWT_SECRET, algorithm="HS256")


async def _cleanup(
    session_factory: Any,
    *,
    refs: list[str],
    event_ids: list[UUID],
    failed_work_ids: list[UUID],
) -> None:
    async with session_factory() as session, session.begin():
        if refs:
            group_ids = list(
                (
                    await session.execute(
                        select(PAYMENT_GROUPS_TABLE.c.payment_group_id).where(
                            PAYMENT_GROUPS_TABLE.c.common_payment_reference.in_(refs)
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
            for ref in refs:
                await session.execute(
                    delete(OUTBOX_EVENTS_TABLE).where(
                        OUTBOX_EVENTS_TABLE.c.message_key.like(f"{ref}|%")
                    )
                )
        if event_ids:
            await session.execute(
                delete(INBOX_EVENTS_TABLE).where(INBOX_EVENTS_TABLE.c.event_id.in_(event_ids))
            )
        if failed_work_ids:
            await session.execute(
                delete(FAILED_WORK_TABLE).where(
                    FAILED_WORK_TABLE.c.failed_work_id.in_(failed_work_ids)
                )
            )


@pytest.mark.asyncio
async def test_waiting_to_matched_mismatch_duplicate_and_idempotency() -> None:
    settings = ReconciliationSettings()
    engine = create_async_engine_from_url(settings.reconciliation_db_url)
    session_factory = create_session_factory(engine)
    before_deadline = datetime(2026, 12, 27, 15, 0, 0, tzinfo=MSK)
    service = ReconciliationService(session_factory, clock=lambda: before_deadline)
    period = date(2026, 12, 27)
    tag = uuid4().hex[:10]
    refs: list[str] = []
    event_ids: list[UUID] = []

    try:
        # 1. WAITING -> MATCHED + redelivery idempotency
        ref_match = f"PAY-MATCH-{tag}"
        refs.append(ref_match)
        e1 = uuid4()
        e2 = uuid4()
        event_ids.extend([e1, e2])
        msg_pps = _make_accepted_message(
            ref=ref_match,
            period=period,
            source_system="PPS",
            source_record_id=f"pps-{tag}-1",
            amount="1500.00",
            event_id=e1,
            offset=1,
        )
        msg_oms = _make_accepted_message(
            ref=ref_match,
            period=period,
            source_system="OMS",
            source_record_id=f"oms-{tag}-1",
            amount="1500.00",
            event_id=e2,
            offset=2,
        )
        await service.process_accepted_record_message(msg_pps)
        # Redelivery must be ignored via inbox_events
        await service.process_accepted_record_message(msg_pps)
        await service.process_accepted_record_message(msg_oms)

        async with session_factory() as session:
            grp = (
                await session.execute(
                    select(PAYMENT_GROUPS_TABLE).where(
                        PAYMENT_GROUPS_TABLE.c.common_payment_reference == ref_match
                    )
                )
            ).one()
            assert grp.current_result_type == ResultType.MATCHED.value
            assert grp.result_version == 2
            hist_count = len(
                (
                    await session.execute(
                        select(RECONCILIATION_RESULT_HISTORY_TABLE).where(
                            RECONCILIATION_RESULT_HISTORY_TABLE.c.payment_group_id
                            == grp.payment_group_id
                        )
                    )
                ).all()
            )
            assert hist_count == 2
            outbox_rows = (
                await session.execute(
                    select(OUTBOX_EVENTS_TABLE).where(
                        OUTBOX_EVENTS_TABLE.c.message_key == f"{ref_match}|{period.isoformat()}"
                    )
                )
            ).all()
            assert len(outbox_rows) == 2

        # 2. AMOUNT_MISMATCH
        ref_mm = f"PAY-MM-{tag}"
        refs.append(ref_mm)
        e3, e4 = uuid4(), uuid4()
        event_ids.extend([e3, e4])
        await service.process_accepted_record_message(
            _make_accepted_message(
                ref=ref_mm,
                period=period,
                source_system="PPS",
                source_record_id=f"pps-{tag}-mm",
                amount="1500.00",
                event_id=e3,
            )
        )
        await service.process_accepted_record_message(
            _make_accepted_message(
                ref=ref_mm,
                period=period,
                source_system="OMS",
                source_record_id=f"oms-{tag}-mm",
                amount="1450.00",
                event_id=e4,
            )
        )
        async with session_factory() as session:
            grp_mm = (
                await session.execute(
                    select(PAYMENT_GROUPS_TABLE).where(
                        PAYMENT_GROUPS_TABLE.c.common_payment_reference == ref_mm
                    )
                )
            ).one()
            assert grp_mm.current_result_type == ResultType.AMOUNT_MISMATCH.value

        # 3. DUPLICATE
        ref_dup = f"PAY-DUP-{tag}"
        refs.append(ref_dup)
        e5, e6 = uuid4(), uuid4()
        event_ids.extend([e5, e6])
        await service.process_accepted_record_message(
            _make_accepted_message(
                ref=ref_dup,
                period=period,
                source_system="PPS",
                source_record_id=f"pps-{tag}-dup1",
                amount="100.00",
                event_id=e5,
            )
        )
        await service.process_accepted_record_message(
            _make_accepted_message(
                ref=ref_dup,
                period=period,
                source_system="PPS",
                source_record_id=f"pps-{tag}-dup2",
                amount="100.00",
                event_id=e6,
            )
        )
        async with session_factory() as session:
            grp_dup = (
                await session.execute(
                    select(PAYMENT_GROUPS_TABLE).where(
                        PAYMENT_GROUPS_TABLE.c.common_payment_reference == ref_dup
                    )
                )
            ).one()
            assert grp_dup.current_result_type == ResultType.DUPLICATE.value
    finally:
        await _cleanup(session_factory, refs=refs, event_ids=event_ids, failed_work_ids=[])
        await engine.dispose()


@pytest.mark.asyncio
async def test_deadline_worker_and_late_arrival() -> None:
    settings = ReconciliationSettings()
    engine = create_async_engine_from_url(settings.reconciliation_db_url)
    session_factory = create_session_factory(engine)
    current_time = datetime(2026, 12, 27, 15, 0, 0, tzinfo=MSK)
    service = ReconciliationService(session_factory, clock=lambda: current_time)
    worker = DeadlineWorker(service)
    period = date(2026, 12, 27)
    tag = uuid4().hex[:10]
    ref = f"PAY-DL-{tag}"
    e1, e2 = uuid4(), uuid4()

    try:
        await service.process_accepted_record_message(
            _make_accepted_message(
                ref=ref,
                period=period,
                source_system="PPS",
                source_record_id=f"pps-{tag}-dl",
                amount="500.00",
                event_id=e1,
            )
        )
        # Advance past deadline (2026-12-29T00:00:00+03:00)
        current_time = datetime(2026, 12, 29, 0, 0, 0, tzinfo=MSK) + timedelta(minutes=1)
        updated = await worker.run_once()
        assert updated >= 1

        async with session_factory() as session:
            grp = (
                await session.execute(
                    select(PAYMENT_GROUPS_TABLE).where(
                        PAYMENT_GROUPS_TABLE.c.common_payment_reference == ref
                    )
                )
            ).one()
            assert grp.current_result_type == ResultType.MISSING.value
            assert grp.result_version == 2

        # Late OMS arrival converts MISSING -> MATCHED
        await service.process_accepted_record_message(
            _make_accepted_message(
                ref=ref,
                period=period,
                source_system="OMS",
                source_record_id=f"oms-{tag}-dl",
                amount="500.00",
                event_id=e2,
            )
        )
        async with session_factory() as session:
            grp_after = (
                await session.execute(
                    select(PAYMENT_GROUPS_TABLE).where(
                        PAYMENT_GROUPS_TABLE.c.common_payment_reference == ref
                    )
                )
            ).one()
            assert grp_after.current_result_type == ResultType.MATCHED.value
            assert grp_after.result_version == 3
    finally:
        await _cleanup(session_factory, refs=[ref], event_ids=[e1, e2], failed_work_ids=[])
        await engine.dispose()


@pytest.mark.asyncio
async def test_dlt_failed_work_and_manual_retry_api() -> None:
    settings = ReconciliationSettings()
    engine = create_async_engine_from_url(settings.reconciliation_db_url)
    session_factory = create_session_factory(engine)
    fake_pub = FakeKafkaPublisher()
    dlt_pub = DltPublisher(fake_pub)
    now = datetime(2026, 12, 27, 15, 0, 0, tzinfo=MSK)
    service = ReconciliationService(
        session_factory,
        dlt_publisher=dlt_pub,
        clock=lambda: now,
    )
    app = create_app(
        service,
        jwt_secret=JWT_SECRET,
        metrics_registry=CollectorRegistry(),
    )
    period = date(2026, 12, 27)
    tag = uuid4().hex[:10]
    ref = f"PAY-RETRY-{tag}"
    refs = [ref]
    failed_work_ids: list[UUID] = []

    try:
        msg = _make_accepted_message(
            ref=ref,
            period=period,
            source_system="PPS",
            source_record_id=f"pps-{tag}-retry",
            amount="900.00",
            offset=42,
        )
        fw_retryable = await service.handle_exhausted_message(
            msg,
            RuntimeError("DB timeout"),
            attempt_count=3,
        )
        failed_work_ids.append(fw_retryable)

        # Verify DLT publish + all 8 x-dlt-* headers
        assert len(fake_pub.published) == 1
        dlt_topic, dlt_key, dlt_val, dlt_headers = fake_pub.published[0]
        assert dlt_topic == "accepted-source-records.dlt"
        assert dlt_key == msg.key
        assert dlt_val == msg.value
        assert dlt_headers is not None
        header_names = {k for k, _ in dlt_headers}
        assert header_names == {
            "x-dlt-failed-work-id",
            "x-dlt-service",
            "x-dlt-original-topic",
            "x-dlt-original-partition",
            "x-dlt-original-offset",
            "x-dlt-reason",
            "x-dlt-attempt-count",
            "x-dlt-failed-at",
        }

        fw_non_retryable = await service.handle_exhausted_message(
            msg,
            NonRetryableError("Bad schema"),
            attempt_count=1,
        )
        failed_work_ids.append(fw_non_retryable)

        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            # 401 unauthenticated
            r401 = await client.post(f"/api/v1/reconciliation/retries/{fw_retryable}")
            assert r401.status_code == 401
            assert r401.json()["error"]["code"] == "UNAUTHENTICATED"

            # 403 SPECIALIST forbidden
            spec_headers = {"Authorization": f"Bearer {_token('specialist.anna', ['SPECIALIST'])}"}
            r403 = await client.post(
                f"/api/v1/reconciliation/retries/{fw_retryable}",
                headers=spec_headers,
            )
            assert r403.status_code == 403
            assert r403.json()["error"]["code"] == "FORBIDDEN"

            op_headers = {
                "Authorization": f"Bearer {_token('operator.ivan', ['SPECIALIST', 'OPERATOR'])}"
            }
            # 422 non-retryable
            r422 = await client.post(
                f"/api/v1/reconciliation/retries/{fw_non_retryable}",
                headers=op_headers,
            )
            assert r422.status_code == 422
            assert r422.json()["error"]["code"] == "WORK_NOT_RETRYABLE"

            # 200 retry succeeds
            r200 = await client.post(
                f"/api/v1/reconciliation/retries/{fw_retryable}",
                headers=op_headers,
            )
            assert r200.status_code == 200
            body = r200.json()
            assert body["status"] == FailedWorkStatus.COMPLETED.value
            assert body["attempt_count"] == 4
            assert body["payment_group"]["common_payment_reference"] == ref
            assert body["payment_group"]["current_result_type"] == ResultType.WAITING.value

            # 409 already completed
            r409_done = await client.post(
                f"/api/v1/reconciliation/retries/{fw_retryable}",
                headers=op_headers,
            )
            assert r409_done.status_code == 409
            assert r409_done.json()["error"]["code"] == "WORK_ALREADY_COMPLETED"

            # 409 retry in progress
            async with session_factory() as session, session.begin():
                fw_in_prog = uuid4()
                failed_work_ids.append(fw_in_prog)
                await session.execute(
                    FAILED_WORK_TABLE.insert().values(
                        failed_work_id=fw_in_prog,
                        source_topic=ACCEPTED_SOURCE_RECORDS_TOPIC,
                        source_event_id=uuid4(),
                        message_key=f"{ref}|{period.isoformat()}",
                        common_payment_reference=ref,
                        reconciliation_period=period,
                        status=FailedWorkStatus.RETRY_IN_PROGRESS.value,
                        is_retryable=True,
                        failure_code="TRANSIENT",
                        failure_reason="in flight",
                        raw_event_payload={},
                        attempt_count=2,
                        last_actor="operator.ivan",
                        correlation_id=uuid4(),
                    )
                )
            r409_prog = await client.post(
                f"/api/v1/reconciliation/retries/{fw_in_prog}",
                headers=op_headers,
            )
            assert r409_prog.status_code == 409
            assert r409_prog.json()["error"]["code"] == "RETRY_IN_PROGRESS"
    finally:
        await _cleanup(
            session_factory,
            refs=refs,
            event_ids=[],
            failed_work_ids=failed_work_ids,
        )
        await engine.dispose()
