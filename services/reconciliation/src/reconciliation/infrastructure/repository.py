"""Async PostgreSQL repository for `reconciliation_db`."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from reconciliation.domain.models import (
    FailedWorkStatus,
    GroupSourceRecord,
    ResultType,
    SourceSystem,
    TriggerReason,
)
from reconciliation.infrastructure.tables import (
    FAILED_WORK_TABLE,
    GROUP_SOURCE_RECORDS_TABLE,
    PAYMENT_GROUPS_TABLE,
    RECONCILIATION_RESULT_HISTORY_TABLE,
)


@dataclass(frozen=True, slots=True)
class PaymentGroupRow:
    """In-memory snapshot of a `payment_groups` row."""

    payment_group_id: UUID
    common_payment_reference: str
    reconciliation_period: date
    current_result_type: ResultType
    result_version: int
    rule_version: str
    deadline_at: datetime
    explanation: str
    evaluated_at: datetime


@dataclass(frozen=True, slots=True)
class FailedWorkRow:
    """In-memory snapshot of a `failed_work` row."""

    failed_work_id: UUID
    source_topic: str
    source_event_id: UUID | None
    message_key: str
    common_payment_reference: str | None
    reconciliation_period: date | None
    status: FailedWorkStatus
    is_retryable: bool
    failure_code: str
    failure_reason: str
    raw_event_payload: dict[str, Any]
    attempt_count: int
    last_actor: str | None
    correlation_id: UUID


def _to_payment_group_row(row: Any) -> PaymentGroupRow:
    return PaymentGroupRow(
        payment_group_id=row.payment_group_id,
        common_payment_reference=row.common_payment_reference,
        reconciliation_period=row.reconciliation_period,
        current_result_type=ResultType(row.current_result_type),
        result_version=row.result_version,
        rule_version=row.rule_version,
        deadline_at=row.deadline_at,
        explanation=row.explanation,
        evaluated_at=row.evaluated_at,
    )


def _to_failed_work_row(row: Any) -> FailedWorkRow:
    return FailedWorkRow(
        failed_work_id=row.failed_work_id,
        source_topic=row.source_topic,
        source_event_id=row.source_event_id,
        message_key=row.message_key,
        common_payment_reference=row.common_payment_reference,
        reconciliation_period=row.reconciliation_period,
        status=FailedWorkStatus(row.status),
        is_retryable=row.is_retryable,
        failure_code=row.failure_code,
        failure_reason=row.failure_reason,
        raw_event_payload=dict(row.raw_event_payload),
        attempt_count=row.attempt_count,
        last_actor=row.last_actor,
        correlation_id=row.correlation_id,
    )


class ReconciliationRepository:
    """Data-access layer operating inside caller-managed `AsyncSession` transactions."""

    async def get_or_create_group_for_update(
        self,
        session: AsyncSession,
        *,
        common_payment_reference: str,
        reconciliation_period: date,
        rule_version: str,
        deadline_at: datetime,
        evaluated_at: datetime,
    ) -> tuple[PaymentGroupRow, bool]:
        """Atomically create (if missing) and lock the payment group row.

        Returns `(group_row, created)`.
        """
        new_id = uuid4()
        insert_stmt = (
            pg_insert(PAYMENT_GROUPS_TABLE)
            .values(
                payment_group_id=new_id,
                common_payment_reference=common_payment_reference,
                reconciliation_period=reconciliation_period,
                current_result_type=ResultType.WAITING.value,
                result_version=1,
                rule_version=rule_version,
                deadline_at=deadline_at,
                explanation="Initial group placeholder before evaluation.",
                evaluated_at=evaluated_at,
            )
            .on_conflict_do_nothing(
                index_elements=[
                    PAYMENT_GROUPS_TABLE.c.common_payment_reference,
                    PAYMENT_GROUPS_TABLE.c.reconciliation_period,
                ]
            )
            .returning(PAYMENT_GROUPS_TABLE.c.payment_group_id)
        )
        inserted_id = (await session.execute(insert_stmt)).scalar_one_or_none()
        created = inserted_id is not None

        select_stmt = (
            select(PAYMENT_GROUPS_TABLE)
            .where(
                PAYMENT_GROUPS_TABLE.c.common_payment_reference == common_payment_reference,
                PAYMENT_GROUPS_TABLE.c.reconciliation_period == reconciliation_period,
            )
            .with_for_update()
        )
        row = (await session.execute(select_stmt)).one()
        return _to_payment_group_row(row), created

    async def insert_source_record(
        self,
        session: AsyncSession,
        *,
        payment_group_id: UUID,
        record: GroupSourceRecord,
    ) -> bool:
        """Insert an accepted source record idempotently; returns True if newly inserted."""
        stmt = (
            pg_insert(GROUP_SOURCE_RECORDS_TABLE)
            .values(
                accepted_record_id=record.accepted_record_id,
                payment_group_id=payment_group_id,
                source_system=record.source_system.value,
                source_record_id=record.source_record_id,
                amount=record.amount,
                currency=record.currency,
                occurrence_time=record.occurrence_time,
                source_produced_time=record.source_produced_time,
                receipt_time=record.receipt_time,
            )
            .on_conflict_do_nothing(
                index_elements=[
                    GROUP_SOURCE_RECORDS_TABLE.c.source_system,
                    GROUP_SOURCE_RECORDS_TABLE.c.source_record_id,
                ]
            )
            .returning(GROUP_SOURCE_RECORDS_TABLE.c.accepted_record_id)
        )
        inserted = (await session.execute(stmt)).scalar_one_or_none()
        return inserted is not None

    async def list_group_source_records(
        self,
        session: AsyncSession,
        payment_group_id: UUID,
    ) -> list[GroupSourceRecord]:
        """Return all accepted source records for a payment group in deterministic order."""
        stmt = (
            select(GROUP_SOURCE_RECORDS_TABLE)
            .where(GROUP_SOURCE_RECORDS_TABLE.c.payment_group_id == payment_group_id)
            .order_by(
                GROUP_SOURCE_RECORDS_TABLE.c.source_system.asc(),
                GROUP_SOURCE_RECORDS_TABLE.c.source_record_id.asc(),
            )
        )
        rows = (await session.execute(stmt)).all()
        return [
            GroupSourceRecord(
                accepted_record_id=r.accepted_record_id,
                source_system=SourceSystem(r.source_system),
                source_record_id=r.source_record_id,
                amount=r.amount,
                currency=r.currency,
                occurrence_time=r.occurrence_time,
                source_produced_time=r.source_produced_time,
                receipt_time=r.receipt_time,
            )
            for r in rows
        ]

    async def update_payment_group(
        self,
        session: AsyncSession,
        *,
        payment_group_id: UUID,
        current_result_type: ResultType,
        result_version: int,
        rule_version: str,
        deadline_at: datetime,
        explanation: str,
        evaluated_at: datetime,
    ) -> None:
        """Update a locked payment group row with its new evaluation result."""
        stmt = (
            update(PAYMENT_GROUPS_TABLE)
            .where(PAYMENT_GROUPS_TABLE.c.payment_group_id == payment_group_id)
            .values(
                current_result_type=current_result_type.value,
                result_version=result_version,
                rule_version=rule_version,
                deadline_at=deadline_at,
                explanation=explanation,
                evaluated_at=evaluated_at,
                updated_at=evaluated_at,
            )
        )
        await session.execute(stmt)

    async def append_result_history(
        self,
        session: AsyncSession,
        *,
        payment_group_id: UUID,
        result_version: int,
        result_type: ResultType,
        trigger_reason: TriggerReason,
        rule_version: str,
        explanation: str,
        evidence_snapshot: dict[str, Any],
        evaluated_at: datetime,
        correlation_id: UUID,
    ) -> UUID:
        """Append an immutable versioned row to `reconciliation_result_history`."""
        history_id = uuid4()
        stmt = RECONCILIATION_RESULT_HISTORY_TABLE.insert().values(
            history_id=history_id,
            payment_group_id=payment_group_id,
            result_version=result_version,
            result_type=result_type.value,
            trigger_reason=trigger_reason.value,
            rule_version=rule_version,
            explanation=explanation,
            evidence_snapshot=evidence_snapshot,
            evaluated_at=evaluated_at,
            correlation_id=correlation_id,
        )
        await session.execute(stmt)
        return history_id

    async def claim_expired_waiting_groups(
        self,
        session: AsyncSession,
        *,
        now: datetime,
        limit: int,
    ) -> list[PaymentGroupRow]:
        """Claim expired `WAITING` groups using `FOR UPDATE SKIP LOCKED`."""
        stmt = (
            select(PAYMENT_GROUPS_TABLE)
            .where(
                PAYMENT_GROUPS_TABLE.c.current_result_type == ResultType.WAITING.value,
                PAYMENT_GROUPS_TABLE.c.deadline_at <= now,
            )
            .order_by(PAYMENT_GROUPS_TABLE.c.deadline_at.asc())
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        rows = (await session.execute(stmt)).all()
        return [_to_payment_group_row(r) for r in rows]

    async def get_payment_group_by_key(
        self,
        session: AsyncSession,
        *,
        common_payment_reference: str,
        reconciliation_period: date,
    ) -> PaymentGroupRow | None:
        """Fetch a payment group by its natural business key."""
        stmt = select(PAYMENT_GROUPS_TABLE).where(
            PAYMENT_GROUPS_TABLE.c.common_payment_reference == common_payment_reference,
            PAYMENT_GROUPS_TABLE.c.reconciliation_period == reconciliation_period,
        )
        row = (await session.execute(stmt)).one_or_none()
        return _to_payment_group_row(row) if row is not None else None

    async def insert_failed_work(
        self,
        session: AsyncSession,
        *,
        failed_work_id: UUID,
        source_topic: str,
        source_event_id: UUID | None,
        message_key: str,
        common_payment_reference: str | None,
        reconciliation_period: date | None,
        status: FailedWorkStatus,
        is_retryable: bool,
        failure_code: str,
        failure_reason: str,
        raw_event_payload: dict[str, Any],
        attempt_count: int,
        last_actor: str | None,
        correlation_id: UUID,
    ) -> None:
        """Persist a new `failed_work` record."""
        stmt = FAILED_WORK_TABLE.insert().values(
            failed_work_id=failed_work_id,
            source_topic=source_topic,
            source_event_id=source_event_id,
            message_key=message_key,
            common_payment_reference=common_payment_reference,
            reconciliation_period=reconciliation_period,
            status=status.value,
            is_retryable=is_retryable,
            failure_code=failure_code,
            failure_reason=failure_reason,
            raw_event_payload=raw_event_payload,
            attempt_count=attempt_count,
            last_actor=last_actor,
            correlation_id=correlation_id,
        )
        await session.execute(stmt)

    async def get_failed_work_for_update(
        self,
        session: AsyncSession,
        failed_work_id: UUID,
    ) -> FailedWorkRow | None:
        """Lock and return a `failed_work` row by primary key."""
        stmt = (
            select(FAILED_WORK_TABLE)
            .where(FAILED_WORK_TABLE.c.failed_work_id == failed_work_id)
            .with_for_update()
        )
        row = (await session.execute(stmt)).one_or_none()
        return _to_failed_work_row(row) if row is not None else None

    async def mark_failed_work_retry_in_progress(
        self,
        session: AsyncSession,
        *,
        failed_work_id: UUID,
        attempt_count: int,
        actor: str,
        updated_at: datetime,
    ) -> None:
        """Transition a `failed_work` row to `RETRY_IN_PROGRESS`."""
        stmt = (
            update(FAILED_WORK_TABLE)
            .where(FAILED_WORK_TABLE.c.failed_work_id == failed_work_id)
            .values(
                status=FailedWorkStatus.RETRY_IN_PROGRESS.value,
                attempt_count=attempt_count,
                last_actor=actor,
                updated_at=updated_at,
            )
        )
        await session.execute(stmt)

    async def mark_failed_work_completed(
        self,
        session: AsyncSession,
        *,
        failed_work_id: UUID,
        actor: str,
        completed_at: datetime,
    ) -> None:
        """Transition a `failed_work` row to `COMPLETED`."""
        stmt = (
            update(FAILED_WORK_TABLE)
            .where(FAILED_WORK_TABLE.c.failed_work_id == failed_work_id)
            .values(
                status=FailedWorkStatus.COMPLETED.value,
                last_actor=actor,
                updated_at=completed_at,
                completed_at=completed_at,
            )
        )
        await session.execute(stmt)

    async def mark_failed_work_retry_failed(
        self,
        session: AsyncSession,
        *,
        failed_work_id: UUID,
        actor: str,
        failure_code: str,
        failure_reason: str,
        updated_at: datetime,
    ) -> None:
        """Revert a `failed_work` row to `FAILED_ELIGIBLE` after a failed retry."""
        stmt = (
            update(FAILED_WORK_TABLE)
            .where(FAILED_WORK_TABLE.c.failed_work_id == failed_work_id)
            .values(
                status=FailedWorkStatus.FAILED_ELIGIBLE.value,
                last_actor=actor,
                failure_code=failure_code,
                failure_reason=failure_reason,
                updated_at=updated_at,
            )
        )
        await session.execute(stmt)
