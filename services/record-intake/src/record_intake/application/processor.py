"""Application processor for `source-payment-records` messages."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from platform_common.db.inbox import try_insert_inbox_event
from platform_common.db.outbox import insert_outbox_event
from platform_common.envelope import EventEnvelope
from platform_common.kafka.consumer import ConsumedMessage
from platform_common.observability.logging import (
    bind_correlation_id,
    clear_correlation_id,
    get_logger,
)
from platform_common.types import utc_now
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from record_intake.domain.models import (
    IntakeEventType,
    IntakeOutcomeType,
    ValidatedSourceRecord,
)
from record_intake.domain.validation import validate_raw_source_record
from record_intake.infrastructure.repository import IntakeRepository
from record_intake.infrastructure.tables import inbox_events, outbox_events

OUTCOMES_TOPIC = "record-intake-outcomes"
ACCEPTED_RECORDS_TOPIC = "accepted-source-records"

logger = get_logger(__name__)


class RecordIntakeProcessor:
    """Validates, deduplicates, persists, and emits outbox events atomically."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        service_name: str = "record-intake-service",
        repository: IntakeRepository | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._service_name = service_name
        self._repository = repository or IntakeRepository()

    def _outcome_business_key(
        self,
        *,
        source_system: str | None,
        source_record_id: str | None,
        fallback_event_id: UUID,
    ) -> str:
        if source_system and source_record_id:
            return f"{source_system}:{source_record_id}"
        return f"UNKNOWN:{fallback_event_id}"

    async def _emit_outcome_event(
        self,
        session: AsyncSession,
        *,
        event_type: IntakeEventType,
        business_key: str,
        correlation_id: UUID,
        event_time: datetime,
        source_event_id: UUID | None,
        source_system: str | None,
        source_record_id: str | None,
        common_payment_reference: str | None,
        reconciliation_period: str | None,
        outcome: IntakeOutcomeType,
        reason_code: str | None,
        reason_message: str | None,
        receipt_time: datetime,
    ) -> None:
        payload: dict[str, Any] = {
            "source_event_id": str(source_event_id) if source_event_id is not None else None,
            "source_system": source_system,
            "source_record_id": source_record_id,
            "common_payment_reference": common_payment_reference,
            "reconciliation_period": reconciliation_period,
            "outcome": outcome.value,
            "reason_code": reason_code,
            "reason_message": reason_message,
            "receipt_time": receipt_time.isoformat(),
        }
        envelope = EventEnvelope[dict[str, Any]](
            event_id=uuid4(),
            event_type=event_type.value,
            schema_version=1,
            event_time=event_time,
            correlation_id=correlation_id,
            producer=self._service_name,
            business_key=business_key,
            payload=payload,
        )
        await insert_outbox_event(
            session,
            topic=OUTCOMES_TOPIC,
            envelope=envelope,
            table=outbox_events,
        )

    async def _emit_accepted_record_event(
        self,
        session: AsyncSession,
        *,
        accepted_record_id: UUID,
        record: ValidatedSourceRecord,
        receipt_time: datetime,
        event_time: datetime,
    ) -> None:
        period_str = record.reconciliation_period.isoformat()
        business_key = f"{record.common_payment_reference}|{period_str}"
        payload: dict[str, Any] = {
            "accepted_record_id": str(accepted_record_id),
            "source_system": record.source_system.value,
            "source_record_id": record.source_record_id,
            "common_payment_reference": record.common_payment_reference,
            "reconciliation_period": period_str,
            "amount": f"{record.amount:.2f}",
            "currency": record.currency,
            "occurrence_time": record.occurrence_time.isoformat(),
            "source_produced_time": record.source_produced_time.isoformat(),
            "receipt_time": receipt_time.isoformat(),
        }
        envelope = EventEnvelope[dict[str, Any]](
            event_id=uuid4(),
            event_type=IntakeEventType.SOURCE_RECORD_ACCEPTED.value,
            schema_version=1,
            event_time=event_time,
            correlation_id=record.correlation_id,
            producer=self._service_name,
            business_key=business_key,
            payload=payload,
        )
        await insert_outbox_event(
            session,
            topic=ACCEPTED_RECORDS_TOPIC,
            envelope=envelope,
            table=outbox_events,
        )

    async def process_message(self, message: ConsumedMessage) -> None:
        """Process a single `source-payment-records` Kafka message in one DB transaction."""
        validation = validate_raw_source_record(message.value)
        receipt_time = utc_now()
        inbox_event_id = (
            validation.source_event_id
            if validation.source_event_id is not None
            else uuid5(NAMESPACE_URL, f"{message.topic}:{message.partition}:{message.offset}")
        )
        bind_correlation_id(str(validation.correlation_id))
        try:
            async with self._session_factory() as session, session.begin():
                inserted = await try_insert_inbox_event(
                    session,
                    event_id=inbox_event_id,
                    topic=message.topic,
                    partition=message.partition,
                    kafka_offset=message.offset,
                    table=inbox_events,
                )
                if not inserted:
                    logger.info(
                        "duplicate_inbox_event_skipped",
                        event_id=str(inbox_event_id),
                        topic=message.topic,
                        partition=message.partition,
                        offset=message.offset,
                    )
                    return

                if not validation.is_valid or validation.record is None:
                    outcome = validation.outcome or IntakeOutcomeType.REJECTED_INVALID
                    business_key = self._outcome_business_key(
                        source_system=validation.source_system,
                        source_record_id=validation.source_record_id,
                        fallback_event_id=inbox_event_id,
                    )
                    await self._repository.insert_intake_outcome(
                        session,
                        outcome_id=uuid4(),
                        source_event_id=validation.source_event_id,
                        source_system=validation.source_system,
                        source_record_id=validation.source_record_id,
                        common_payment_reference=validation.common_payment_reference,
                        reconciliation_period=validation.reconciliation_period,
                        outcome=outcome,
                        reason_code=validation.reason_code,
                        reason_message=validation.reason_message,
                        raw_payload=validation.raw_payload,
                        receipt_time=receipt_time,
                        correlation_id=validation.correlation_id,
                    )
                    await self._emit_outcome_event(
                        session,
                        event_type=IntakeEventType.RECORD_REJECTED,
                        business_key=business_key,
                        correlation_id=validation.correlation_id,
                        event_time=receipt_time,
                        source_event_id=validation.source_event_id,
                        source_system=validation.source_system,
                        source_record_id=validation.source_record_id,
                        common_payment_reference=validation.common_payment_reference,
                        reconciliation_period=(
                            validation.reconciliation_period.isoformat()
                            if validation.reconciliation_period is not None
                            else None
                        ),
                        outcome=outcome,
                        reason_code=validation.reason_code,
                        reason_message=validation.reason_message,
                        receipt_time=receipt_time,
                    )
                    logger.info(
                        "source_record_rejected",
                        outcome=outcome.value,
                        reason_code=validation.reason_code,
                        business_key=business_key,
                    )
                    return

                record = validation.record
                business_key = f"{record.source_system.value}:{record.source_record_id}"
                period_str = record.reconciliation_period.isoformat()
                accepted_record_id = uuid4()

                inserted_id = await self._repository.try_insert_accepted_record(
                    session,
                    accepted_record_id=accepted_record_id,
                    record=record,
                    receipt_time=receipt_time,
                )

                if inserted_id is not None:
                    await self._repository.insert_intake_outcome(
                        session,
                        outcome_id=uuid4(),
                        source_event_id=record.source_event_id,
                        source_system=record.source_system.value,
                        source_record_id=record.source_record_id,
                        common_payment_reference=record.common_payment_reference,
                        reconciliation_period=record.reconciliation_period,
                        outcome=IntakeOutcomeType.ACCEPTED,
                        reason_code=None,
                        reason_message=None,
                        raw_payload=validation.raw_payload,
                        receipt_time=receipt_time,
                        correlation_id=record.correlation_id,
                    )
                    await self._emit_outcome_event(
                        session,
                        event_type=IntakeEventType.RECORD_ACCEPTED,
                        business_key=business_key,
                        correlation_id=record.correlation_id,
                        event_time=receipt_time,
                        source_event_id=record.source_event_id,
                        source_system=record.source_system.value,
                        source_record_id=record.source_record_id,
                        common_payment_reference=record.common_payment_reference,
                        reconciliation_period=period_str,
                        outcome=IntakeOutcomeType.ACCEPTED,
                        reason_code=None,
                        reason_message=None,
                        receipt_time=receipt_time,
                    )
                    await self._emit_accepted_record_event(
                        session,
                        accepted_record_id=inserted_id,
                        record=record,
                        receipt_time=receipt_time,
                        event_time=receipt_time,
                    )
                    logger.info(
                        "source_record_accepted",
                        accepted_record_id=str(inserted_id),
                        business_key=business_key,
                    )
                    return

                existing_hash = await self._repository.get_accepted_record_hash(
                    session,
                    source_system=record.source_system.value,
                    source_record_id=record.source_record_id,
                )
                if existing_hash == record.canonical_payload_hash:
                    await self._repository.insert_intake_outcome(
                        session,
                        outcome_id=uuid4(),
                        source_event_id=record.source_event_id,
                        source_system=record.source_system.value,
                        source_record_id=record.source_record_id,
                        common_payment_reference=record.common_payment_reference,
                        reconciliation_period=record.reconciliation_period,
                        outcome=IntakeOutcomeType.REDELIVERED_IDENTICAL,
                        reason_code=None,
                        reason_message="identical payload already accepted",
                        raw_payload=validation.raw_payload,
                        receipt_time=receipt_time,
                        correlation_id=record.correlation_id,
                    )
                    await self._emit_outcome_event(
                        session,
                        event_type=IntakeEventType.RECORD_REDELIVERED,
                        business_key=business_key,
                        correlation_id=record.correlation_id,
                        event_time=receipt_time,
                        source_event_id=record.source_event_id,
                        source_system=record.source_system.value,
                        source_record_id=record.source_record_id,
                        common_payment_reference=record.common_payment_reference,
                        reconciliation_period=period_str,
                        outcome=IntakeOutcomeType.REDELIVERED_IDENTICAL,
                        reason_code=None,
                        reason_message="identical payload already accepted",
                        receipt_time=receipt_time,
                    )
                    logger.info(
                        "source_record_redelivered_identical",
                        business_key=business_key,
                    )
                    return

                await self._repository.insert_intake_outcome(
                    session,
                    outcome_id=uuid4(),
                    source_event_id=record.source_event_id,
                    source_system=record.source_system.value,
                    source_record_id=record.source_record_id,
                    common_payment_reference=record.common_payment_reference,
                    reconciliation_period=record.reconciliation_period,
                    outcome=IntakeOutcomeType.REJECTED_CONFLICT,
                    reason_code="SOURCE_RECORD_CONFLICT",
                    reason_message=(
                        "source record identity already exists with a different payload"
                    ),
                    raw_payload=validation.raw_payload,
                    receipt_time=receipt_time,
                    correlation_id=record.correlation_id,
                )
                await self._emit_outcome_event(
                    session,
                    event_type=IntakeEventType.RECORD_CONFLICT,
                    business_key=business_key,
                    correlation_id=record.correlation_id,
                    event_time=receipt_time,
                    source_event_id=record.source_event_id,
                    source_system=record.source_system.value,
                    source_record_id=record.source_record_id,
                    common_payment_reference=record.common_payment_reference,
                    reconciliation_period=period_str,
                    outcome=IntakeOutcomeType.REJECTED_CONFLICT,
                    reason_code="SOURCE_RECORD_CONFLICT",
                    reason_message=(
                        "source record identity already exists with a different payload"
                    ),
                    receipt_time=receipt_time,
                )
                logger.warning(
                    "source_record_conflict",
                    business_key=business_key,
                )
        finally:
            clear_correlation_id()
