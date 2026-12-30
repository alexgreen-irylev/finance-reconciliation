"""Application service orchestrating reconciliation, deadlines, DLT, and manual retries."""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import Callable
from datetime import date, datetime
from typing import Any
from uuid import UUID, uuid4

from platform_common.db.inbox import try_insert_inbox_event
from platform_common.db.outbox import insert_outbox_event
from platform_common.envelope import EventEnvelope
from platform_common.kafka.consumer import ConsumedMessage, NonRetryableError
from platform_common.kafka.dlt import DltMetadata, DltPublisher
from platform_common.observability.logging import bind_correlation_id, get_logger
from platform_common.types import utc_now
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from reconciliation.application.schemas import (
    ACCEPTED_SOURCE_RECORDS_TOPIC,
    PROCESSING_EVENTS_TOPIC,
    PRODUCER_NAME,
    RECONCILIATION_RESULTS_TOPIC,
    AcceptedSourceRecordPayload,
    build_processing_event_envelope,
    build_reconciliation_result_envelope,
    build_source_records_snapshot,
)
from reconciliation.domain.evaluator import compute_deadline, evaluate_payment_group
from reconciliation.domain.models import (
    FailedWorkNotFoundError,
    FailedWorkStatus,
    RetryExecutionFailedError,
    RetryInProgressError,
    TriggerReason,
    WorkAlreadyCompletedError,
    WorkNotRetryableError,
)
from reconciliation.infrastructure.repository import ReconciliationRepository
from reconciliation.infrastructure.tables import INBOX_EVENTS_TABLE, OUTBOX_EVENTS_TABLE

logger = get_logger(__name__)

ClockFn = Callable[[], datetime]


class ReconciliationService:
    """Core orchestration for accepted source records, deadlines, DLT, and retries."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        repository: ReconciliationRepository | None = None,
        dlt_publisher: DltPublisher | None = None,
        service_name: str = PRODUCER_NAME,
        rule_version: str = "mvp-v1",
        clock: ClockFn = utc_now,
    ) -> None:
        self._session_factory = session_factory
        self._repo = repository or ReconciliationRepository()
        self._dlt_publisher = dlt_publisher
        self._service_name = service_name
        self._rule_version = rule_version
        self._clock = clock

    async def process_accepted_record_message(self, message: ConsumedMessage) -> None:
        """Consume one `accepted-source-records` message inside a single DB transaction."""
        envelope = self._parse_accepted_envelope(message.value)
        bind_correlation_id(str(envelope.correlation_id))

        async with self._session_factory() as session, session.begin():
            inserted = await try_insert_inbox_event(
                session,
                event_id=envelope.event_id,
                topic=message.topic,
                partition=message.partition,
                kafka_offset=message.offset,
                table=INBOX_EVENTS_TABLE,
            )
            if not inserted:
                logger.info(
                    "duplicate_inbox_event_skipped",
                    event_id=str(envelope.event_id),
                    topic=message.topic,
                    offset=message.offset,
                )
                return

            await self._apply_accepted_record(
                session,
                payload=envelope.payload,
                correlation_id=envelope.correlation_id,
                trigger_reason=TriggerReason.RECORD_ACCEPTED,
            )

    def _parse_accepted_envelope(
        self,
        raw: bytes,
    ) -> EventEnvelope[AcceptedSourceRecordPayload]:
        try:
            return EventEnvelope[AcceptedSourceRecordPayload].from_kafka_bytes(raw)
        except (UnicodeDecodeError, ValidationError, ValueError) as exc:
            raise NonRetryableError(f"Invalid accepted-source-records envelope: {exc}") from exc

    async def _apply_accepted_record(
        self,
        session: AsyncSession,
        *,
        payload: AcceptedSourceRecordPayload,
        correlation_id: UUID,
        trigger_reason: TriggerReason,
    ) -> dict[str, Any]:
        now = self._clock()
        deadline_at = compute_deadline(payload.reconciliation_period)

        group, created = await self._repo.get_or_create_group_for_update(
            session,
            common_payment_reference=payload.common_payment_reference,
            reconciliation_period=payload.reconciliation_period,
            rule_version=self._rule_version,
            deadline_at=deadline_at,
            evaluated_at=now,
        )

        record_inserted = await self._repo.insert_source_record(
            session,
            payment_group_id=group.payment_group_id,
            record=payload.to_group_source_record(),
        )

        all_records = await self._repo.list_group_source_records(
            session,
            group.payment_group_id,
        )
        evaluation = evaluate_payment_group(
            all_records,
            reconciliation_period=payload.reconciliation_period,
            evaluated_at=now,
            rule_version=self._rule_version,
        )

        if created:
            next_version = 1
            previous_result_type = None
        elif record_inserted or evaluation.result_type != group.current_result_type:
            next_version = group.result_version + 1
            previous_result_type = group.current_result_type
        else:
            # Already recorded and evaluation unchanged (e.g. idempotent manual retry).
            return {
                "common_payment_reference": group.common_payment_reference,
                "reconciliation_period": group.reconciliation_period.isoformat(),
                "current_result_type": group.current_result_type.value,
                "result_version": group.result_version,
            }

        await self._repo.update_payment_group(
            session,
            payment_group_id=group.payment_group_id,
            current_result_type=evaluation.result_type,
            result_version=next_version,
            rule_version=evaluation.rule_version,
            deadline_at=evaluation.deadline_at,
            explanation=evaluation.explanation,
            evaluated_at=evaluation.evaluated_at,
        )

        evidence_snapshot: dict[str, Any] = {
            "present_sources": [s.value for s in evaluation.present_sources],
            "missing_sources": [s.value for s in evaluation.missing_sources],
            "duplicated_sources": [s.value for s in evaluation.duplicated_sources],
            "comparison": (
                {
                    "pps_amount": f"{evaluation.comparison.pps_amount:.2f}",
                    "oms_amount": f"{evaluation.comparison.oms_amount:.2f}",
                    "amount_difference": f"{evaluation.comparison.amount_difference:.2f}",
                    "currency": evaluation.comparison.currency,
                }
                if evaluation.comparison is not None
                else None
            ),
            "source_records": build_source_records_snapshot(all_records),
        }
        await self._repo.append_result_history(
            session,
            payment_group_id=group.payment_group_id,
            result_version=next_version,
            result_type=evaluation.result_type,
            trigger_reason=trigger_reason,
            rule_version=evaluation.rule_version,
            explanation=evaluation.explanation,
            evidence_snapshot=evidence_snapshot,
            evaluated_at=evaluation.evaluated_at,
            correlation_id=correlation_id,
        )

        result_envelope = build_reconciliation_result_envelope(
            payment_group_id=group.payment_group_id,
            common_payment_reference=payload.common_payment_reference,
            reconciliation_period=payload.reconciliation_period,
            result_version=next_version,
            previous_result_type=previous_result_type,
            trigger_reason=trigger_reason,
            evaluation=evaluation,
            source_records=all_records,
            correlation_id=correlation_id,
            event_time=now,
            producer=self._service_name,
        )
        await insert_outbox_event(
            session,
            topic=RECONCILIATION_RESULTS_TOPIC,
            envelope=result_envelope,
            table=OUTBOX_EVENTS_TABLE,
        )

        return {
            "common_payment_reference": payload.common_payment_reference,
            "reconciliation_period": payload.reconciliation_period.isoformat(),
            "current_result_type": evaluation.result_type.value,
            "result_version": next_version,
        }

    async def handle_exhausted_message(
        self,
        message: ConsumedMessage,
        exc: Exception,
        attempt_count: int,
    ) -> UUID:
        """Publish raw message to DLT, record `failed_work`, and emit `PROCESSING_FAILED`."""
        now = self._clock()
        failed_work_id = uuid4()
        is_retryable = not isinstance(exc, NonRetryableError)
        status = (
            FailedWorkStatus.FAILED_ELIGIBLE
            if is_retryable
            else FailedWorkStatus.FAILED_NON_RETRYABLE
        )
        failure_code = "INVALID_EVENT_PAYLOAD" if not is_retryable else "TRANSIENT_PROCESSING_ERROR"
        failure_reason = str(exc)

        raw_payload: dict[str, Any]
        source_event_id: UUID | None = None
        common_payment_reference: str | None = None
        reconciliation_period: date | None = None
        correlation_id = uuid4()
        message_key = (
            message.key.decode("utf-8", errors="replace") if message.key is not None else ""
        )

        try:
            decoded = json.loads(message.value.decode("utf-8"))
            if isinstance(decoded, dict):
                raw_payload = decoded
                if "event_id" in decoded:
                    try:
                        source_event_id = UUID(str(decoded["event_id"]))
                    except ValueError:
                        source_event_id = None
                if "correlation_id" in decoded:
                    with contextlib.suppress(ValueError):
                        correlation_id = UUID(str(decoded["correlation_id"]))
                if not message_key and isinstance(decoded.get("business_key"), str):
                    message_key = decoded["business_key"]
                inner = decoded.get("payload")
                if isinstance(inner, dict):
                    if isinstance(inner.get("common_payment_reference"), str):
                        common_payment_reference = inner["common_payment_reference"]
                    if isinstance(inner.get("reconciliation_period"), str):
                        try:
                            reconciliation_period = date.fromisoformat(
                                inner["reconciliation_period"]
                            )
                        except ValueError:
                            reconciliation_period = None
            else:
                raw_payload = {"raw_value": str(decoded)}
        except (UnicodeDecodeError, json.JSONDecodeError):
            raw_payload = {"raw_text": message.value.decode("utf-8", errors="replace")}

        if not message_key:
            message_key = f"{message.topic}:{message.partition}:{message.offset}"

        if self._dlt_publisher is not None:
            metadata = DltMetadata(
                failed_work_id=failed_work_id,
                service=self._service_name,
                original_topic=message.topic,
                original_partition=message.partition,
                original_offset=message.offset,
                reason=failure_code,
                attempt_count=max(attempt_count, 1),
                failed_at=now,
            )
            await self._dlt_publisher.publish_to_dlt(
                raw_value=message.value,
                key=message.key,
                metadata=metadata,
            )

        async with self._session_factory() as session, session.begin():
            await self._repo.insert_failed_work(
                session,
                failed_work_id=failed_work_id,
                source_topic=message.topic,
                source_event_id=source_event_id,
                message_key=message_key,
                common_payment_reference=common_payment_reference,
                reconciliation_period=reconciliation_period,
                status=status,
                is_retryable=is_retryable,
                failure_code=failure_code,
                failure_reason=failure_reason,
                raw_event_payload=raw_payload,
                attempt_count=max(attempt_count, 1),
                last_actor=f"system:{self._service_name}",
                correlation_id=correlation_id,
            )

            proc_envelope = build_processing_event_envelope(
                event_type="PROCESSING_FAILED",
                failed_work_id=failed_work_id,
                business_key=message_key,
                source_topic=message.topic,
                source_event_id=source_event_id,
                common_payment_reference=common_payment_reference,
                reconciliation_period=reconciliation_period,
                status=status,
                is_retryable=is_retryable,
                attempt_count=max(attempt_count, 1),
                failure_code=failure_code,
                failure_reason=failure_reason,
                actor=f"system:{self._service_name}",
                correlation_id=correlation_id,
                event_time=now,
                service_name=self._service_name,
            )
            await insert_outbox_event(
                session,
                topic=PROCESSING_EVENTS_TOPIC,
                envelope=proc_envelope,
                table=OUTBOX_EVENTS_TABLE,
            )

        return failed_work_id

    async def evaluate_expired_deadlines(
        self,
        *,
        now: datetime | None = None,
        batch_size: int = 200,
    ) -> int:
        """Re-evaluate expired `WAITING` groups and emit `DEADLINE_EXPIRED` results."""
        evaluated_at = now or self._clock()
        updated_count = 0

        async with self._session_factory() as session, session.begin():
            groups = await self._repo.claim_expired_waiting_groups(
                session,
                now=evaluated_at,
                limit=batch_size,
            )
            for group in groups:
                records = await self._repo.list_group_source_records(
                    session,
                    group.payment_group_id,
                )
                if not records:
                    continue
                evaluation = evaluate_payment_group(
                    records,
                    reconciliation_period=group.reconciliation_period,
                    evaluated_at=evaluated_at,
                    rule_version=self._rule_version,
                )
                if evaluation.result_type == group.current_result_type:
                    continue

                next_version = group.result_version + 1
                correlation_id = uuid4()
                await self._repo.update_payment_group(
                    session,
                    payment_group_id=group.payment_group_id,
                    current_result_type=evaluation.result_type,
                    result_version=next_version,
                    rule_version=evaluation.rule_version,
                    deadline_at=evaluation.deadline_at,
                    explanation=evaluation.explanation,
                    evaluated_at=evaluation.evaluated_at,
                )
                evidence_snapshot: dict[str, Any] = {
                    "present_sources": [s.value for s in evaluation.present_sources],
                    "missing_sources": [s.value for s in evaluation.missing_sources],
                    "duplicated_sources": [s.value for s in evaluation.duplicated_sources],
                    "comparison": None,
                    "source_records": build_source_records_snapshot(records),
                }
                await self._repo.append_result_history(
                    session,
                    payment_group_id=group.payment_group_id,
                    result_version=next_version,
                    result_type=evaluation.result_type,
                    trigger_reason=TriggerReason.DEADLINE_EXPIRED,
                    rule_version=evaluation.rule_version,
                    explanation=evaluation.explanation,
                    evidence_snapshot=evidence_snapshot,
                    evaluated_at=evaluation.evaluated_at,
                    correlation_id=correlation_id,
                )
                result_envelope = build_reconciliation_result_envelope(
                    payment_group_id=group.payment_group_id,
                    common_payment_reference=group.common_payment_reference,
                    reconciliation_period=group.reconciliation_period,
                    result_version=next_version,
                    previous_result_type=group.current_result_type,
                    trigger_reason=TriggerReason.DEADLINE_EXPIRED,
                    evaluation=evaluation,
                    source_records=records,
                    correlation_id=correlation_id,
                    event_time=evaluated_at,
                    producer=self._service_name,
                )
                await insert_outbox_event(
                    session,
                    topic=RECONCILIATION_RESULTS_TOPIC,
                    envelope=result_envelope,
                    table=OUTBOX_EVENTS_TABLE,
                )
                updated_count += 1

        return updated_count

    async def execute_manual_retry(
        self,
        failed_work_id: UUID,
        *,
        actor: str,
        correlation_id: UUID,
    ) -> dict[str, Any]:
        """Execute a 3-transaction operator manual retry for a `failed_work` item."""
        now = self._clock()
        bind_correlation_id(str(correlation_id))

        # Tx1: validate and claim FAILED_ELIGIBLE -> RETRY_IN_PROGRESS
        async with self._session_factory() as session, session.begin():
            fw = await self._repo.get_failed_work_for_update(session, failed_work_id)
            if fw is None:
                raise FailedWorkNotFoundError(f"failed_work_id={failed_work_id} not found")

            if fw.status == FailedWorkStatus.COMPLETED:
                current_result: dict[str, Any] = {}
                if fw.common_payment_reference and fw.reconciliation_period:
                    grp = await self._repo.get_payment_group_by_key(
                        session,
                        common_payment_reference=fw.common_payment_reference,
                        reconciliation_period=fw.reconciliation_period,
                    )
                    if grp is not None:
                        current_result = {
                            "common_payment_reference": grp.common_payment_reference,
                            "reconciliation_period": grp.reconciliation_period.isoformat(),
                            "current_result_type": grp.current_result_type.value,
                            "result_version": grp.result_version,
                        }
                raise WorkAlreadyCompletedError(current_result=current_result)

            if not fw.is_retryable or fw.status == FailedWorkStatus.FAILED_NON_RETRYABLE:
                raise WorkNotRetryableError(fw.failure_reason)

            if fw.status == FailedWorkStatus.RETRY_IN_PROGRESS:
                raise RetryInProgressError(
                    f"Retry already in progress for failed_work_id={failed_work_id}"
                )

            next_attempt = fw.attempt_count + 1
            await self._repo.mark_failed_work_retry_in_progress(
                session,
                failed_work_id=fw.failed_work_id,
                attempt_count=next_attempt,
                actor=actor,
                updated_at=now,
            )
            started_envelope = build_processing_event_envelope(
                event_type="RETRY_STARTED",
                failed_work_id=fw.failed_work_id,
                business_key=fw.message_key,
                source_topic=fw.source_topic,
                source_event_id=fw.source_event_id,
                common_payment_reference=fw.common_payment_reference,
                reconciliation_period=fw.reconciliation_period,
                status=FailedWorkStatus.RETRY_IN_PROGRESS,
                is_retryable=fw.is_retryable,
                attempt_count=next_attempt,
                failure_code=fw.failure_code,
                failure_reason=fw.failure_reason,
                actor=actor,
                correlation_id=correlation_id,
                event_time=now,
                service_name=self._service_name,
            )
            await insert_outbox_event(
                session,
                topic=PROCESSING_EVENTS_TOPIC,
                envelope=started_envelope,
                table=OUTBOX_EVENTS_TABLE,
            )

        # Tx2: re-apply stored payload idempotently + mark COMPLETED + emit RETRY_SUCCEEDED
        try:
            async with self._session_factory() as session, session.begin():
                envelope = EventEnvelope[AcceptedSourceRecordPayload].model_validate(
                    fw.raw_event_payload
                )
                group_summary = await self._apply_accepted_record(
                    session,
                    payload=envelope.payload,
                    correlation_id=correlation_id,
                    trigger_reason=TriggerReason.MANUAL_RETRY,
                )
                completed_at = self._clock()
                await self._repo.mark_failed_work_completed(
                    session,
                    failed_work_id=fw.failed_work_id,
                    actor=actor,
                    completed_at=completed_at,
                )
                succeeded_envelope = build_processing_event_envelope(
                    event_type="RETRY_SUCCEEDED",
                    failed_work_id=fw.failed_work_id,
                    business_key=fw.message_key,
                    source_topic=fw.source_topic,
                    source_event_id=fw.source_event_id,
                    common_payment_reference=fw.common_payment_reference,
                    reconciliation_period=fw.reconciliation_period,
                    status=FailedWorkStatus.COMPLETED,
                    is_retryable=fw.is_retryable,
                    attempt_count=next_attempt,
                    failure_code=fw.failure_code,
                    failure_reason=fw.failure_reason,
                    actor=actor,
                    correlation_id=correlation_id,
                    event_time=completed_at,
                    service_name=self._service_name,
                )
                await insert_outbox_event(
                    session,
                    topic=PROCESSING_EVENTS_TOPIC,
                    envelope=succeeded_envelope,
                    table=OUTBOX_EVENTS_TABLE,
                )
                return {
                    "failed_work_id": str(fw.failed_work_id),
                    "status": FailedWorkStatus.COMPLETED.value,
                    "attempt_count": next_attempt,
                    "payment_group": group_summary,
                }
        except Exception as exc:
            # Tx3: revert to FAILED_ELIGIBLE + emit RETRY_FAILED
            failed_at = self._clock()
            reason = str(exc)
            async with self._session_factory() as session, session.begin():
                await self._repo.mark_failed_work_retry_failed(
                    session,
                    failed_work_id=fw.failed_work_id,
                    actor=actor,
                    failure_code="RETRY_EXECUTION_FAILED",
                    failure_reason=reason,
                    updated_at=failed_at,
                )
                failed_envelope = build_processing_event_envelope(
                    event_type="RETRY_FAILED",
                    failed_work_id=fw.failed_work_id,
                    business_key=fw.message_key,
                    source_topic=fw.source_topic,
                    source_event_id=fw.source_event_id,
                    common_payment_reference=fw.common_payment_reference,
                    reconciliation_period=fw.reconciliation_period,
                    status=FailedWorkStatus.FAILED_ELIGIBLE,
                    is_retryable=True,
                    attempt_count=next_attempt,
                    failure_code="RETRY_EXECUTION_FAILED",
                    failure_reason=reason,
                    actor=actor,
                    correlation_id=correlation_id,
                    event_time=failed_at,
                    service_name=self._service_name,
                )
                await insert_outbox_event(
                    session,
                    topic=PROCESSING_EVENTS_TOPIC,
                    envelope=failed_envelope,
                    table=OUTBOX_EVENTS_TABLE,
                )
            raise RetryExecutionFailedError(reason) from exc


class DeadlineWorker:
    """Background loop that periodically evaluates expired `WAITING` payment groups."""

    def __init__(
        self,
        service: ReconciliationService,
        *,
        poll_interval_seconds: float = 5.0,
        batch_size: int = 200,
    ) -> None:
        self._service = service
        self._poll_interval_seconds = poll_interval_seconds
        self._batch_size = batch_size

    async def run_once(self) -> int:
        return await self._service.evaluate_expired_deadlines(batch_size=self._batch_size)

    async def run(self, stop_event: asyncio.Event) -> None:
        while not stop_event.is_set():
            updated = await self.run_once()
            if updated == 0:
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=self._poll_interval_seconds)
                except TimeoutError:
                    continue


__all__ = ["ACCEPTED_SOURCE_RECORDS_TOPIC", "DeadlineWorker", "ReconciliationService"]
