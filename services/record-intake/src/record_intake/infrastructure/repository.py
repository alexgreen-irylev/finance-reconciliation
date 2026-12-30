"""Async PostgreSQL repository for `intake_db`."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from record_intake.domain.models import IntakeOutcomeType, ValidatedSourceRecord
from record_intake.infrastructure.tables import accepted_source_records, intake_outcomes


class IntakeRepository:
    """Data access helpers operating within a caller-managed AsyncSession transaction."""

    async def try_insert_accepted_record(
        self,
        session: AsyncSession,
        *,
        accepted_record_id: UUID,
        record: ValidatedSourceRecord,
        receipt_time: datetime,
    ) -> UUID | None:
        """Insert a new accepted record unless `(source_system, source_record_id)` exists."""
        stmt = (
            pg_insert(accepted_source_records)
            .values(
                accepted_record_id=accepted_record_id,
                source_system=record.source_system.value,
                source_record_id=record.source_record_id,
                common_payment_reference=record.common_payment_reference,
                reconciliation_period=record.reconciliation_period,
                amount=record.amount,
                currency=record.currency,
                occurrence_time=record.occurrence_time,
                source_produced_time=record.source_produced_time,
                receipt_time=receipt_time,
                canonical_payload_hash=record.canonical_payload_hash,
                correlation_id=record.correlation_id,
            )
            .on_conflict_do_nothing(
                index_elements=[
                    accepted_source_records.c.source_system,
                    accepted_source_records.c.source_record_id,
                ]
            )
            .returning(accepted_source_records.c.accepted_record_id)
        )
        result = await session.execute(stmt)
        inserted_id: UUID | None = result.scalar_one_or_none()
        return inserted_id

    async def get_accepted_record_hash(
        self,
        session: AsyncSession,
        *,
        source_system: str,
        source_record_id: str,
    ) -> str | None:
        """Return the stored `canonical_payload_hash` for an existing accepted record."""
        stmt = select(accepted_source_records.c.canonical_payload_hash).where(
            accepted_source_records.c.source_system == source_system,
            accepted_source_records.c.source_record_id == source_record_id,
        )
        result = await session.execute(stmt)
        existing_hash: str | None = result.scalar_one_or_none()
        return existing_hash

    async def insert_intake_outcome(
        self,
        session: AsyncSession,
        *,
        outcome_id: UUID,
        source_event_id: UUID | None,
        source_system: str | None,
        source_record_id: str | None,
        common_payment_reference: str | None,
        reconciliation_period: date | None,
        outcome: IntakeOutcomeType,
        reason_code: str | None,
        reason_message: str | None,
        raw_payload: dict[str, Any],
        receipt_time: datetime,
        correlation_id: UUID,
    ) -> None:
        """Persist an immutable intake classification record."""
        stmt = intake_outcomes.insert().values(
            outcome_id=outcome_id,
            source_event_id=source_event_id,
            source_system=source_system,
            source_record_id=source_record_id,
            common_payment_reference=common_payment_reference,
            reconciliation_period=reconciliation_period,
            outcome=outcome.value,
            reason_code=reason_code,
            reason_message=reason_message,
            raw_payload=raw_payload,
            receipt_time=receipt_time,
            correlation_id=correlation_id,
        )
        await session.execute(stmt)
