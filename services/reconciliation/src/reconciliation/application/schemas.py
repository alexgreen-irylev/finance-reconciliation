"""Pydantic event schemas and envelope builders matching `docs/04-schemas/kafka-events.md`."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from typing import Any
from uuid import UUID, uuid4

from platform_common.envelope import EventEnvelope
from platform_common.types import AwareDatetime, PositiveDecimalAmount
from pydantic import BaseModel, ConfigDict

from reconciliation.domain.models import (
    EvaluationResult,
    FailedWorkStatus,
    GroupSourceRecord,
    ResultType,
    SourceSystem,
    TriggerReason,
)

ACCEPTED_SOURCE_RECORDS_TOPIC = "accepted-source-records"
RECONCILIATION_RESULTS_TOPIC = "reconciliation-results"
PROCESSING_EVENTS_TOPIC = "processing-events"
PRODUCER_NAME = "reconciliation-service"


class AcceptedSourceRecordPayload(BaseModel):
    """Payload schema for `accepted-source-records` events (Section 5.3)."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    accepted_record_id: UUID
    source_system: SourceSystem
    source_record_id: str
    common_payment_reference: str
    reconciliation_period: date
    amount: PositiveDecimalAmount
    currency: str = "RUB"
    occurrence_time: AwareDatetime
    source_produced_time: AwareDatetime
    receipt_time: AwareDatetime

    def to_group_source_record(self) -> GroupSourceRecord:
        return GroupSourceRecord(
            accepted_record_id=self.accepted_record_id,
            source_system=self.source_system,
            source_record_id=self.source_record_id,
            amount=self.amount,
            currency=self.currency,
            occurrence_time=self.occurrence_time,
            source_produced_time=self.source_produced_time,
            receipt_time=self.receipt_time,
        )


def build_source_records_snapshot(records: Sequence[GroupSourceRecord]) -> list[dict[str, Any]]:
    """Serialize group source records in deterministic order with exact decimal strings."""
    ordered = sorted(records, key=lambda r: (r.source_system.value, r.source_record_id))
    return [
        {
            "accepted_record_id": str(rec.accepted_record_id),
            "source_system": rec.source_system.value,
            "source_record_id": rec.source_record_id,
            "amount": f"{rec.amount:.2f}",
            "currency": rec.currency,
            "occurrence_time": rec.occurrence_time.isoformat(),
            "receipt_time": rec.receipt_time.isoformat(),
        }
        for rec in ordered
    ]


def build_reconciliation_result_envelope(
    *,
    payment_group_id: UUID,
    common_payment_reference: str,
    reconciliation_period: date,
    result_version: int,
    previous_result_type: ResultType | None,
    trigger_reason: TriggerReason,
    evaluation: EvaluationResult,
    source_records: Sequence[GroupSourceRecord],
    correlation_id: UUID,
    event_time: datetime,
    producer: str = PRODUCER_NAME,
) -> EventEnvelope[dict[str, Any]]:
    """Build a `reconciliation-results` envelope matching Section 5.4."""
    comparison_payload: dict[str, Any] | None = None
    if evaluation.comparison is not None:
        comparison_payload = {
            "pps_amount": f"{evaluation.comparison.pps_amount:.2f}",
            "oms_amount": f"{evaluation.comparison.oms_amount:.2f}",
            "amount_difference": f"{evaluation.comparison.amount_difference:.2f}",
            "currency": evaluation.comparison.currency,
        }

    business_key = f"{common_payment_reference}|{reconciliation_period.isoformat()}"
    payload: dict[str, Any] = {
        "payment_group_id": str(payment_group_id),
        "common_payment_reference": common_payment_reference,
        "reconciliation_period": reconciliation_period.isoformat(),
        "result_version": result_version,
        "result_type": evaluation.result_type.value,
        "previous_result_type": (
            previous_result_type.value if previous_result_type is not None else None
        ),
        "trigger_reason": trigger_reason.value,
        "rule_version": evaluation.rule_version,
        "deadline_at": evaluation.deadline_at.isoformat(),
        "evaluated_at": evaluation.evaluated_at.isoformat(),
        "explanation": evaluation.explanation,
        "present_sources": [s.value for s in evaluation.present_sources],
        "missing_sources": [s.value for s in evaluation.missing_sources],
        "duplicated_sources": [s.value for s in evaluation.duplicated_sources],
        "comparison": comparison_payload,
        "source_records": build_source_records_snapshot(source_records),
    }
    return EventEnvelope[dict[str, Any]](
        event_id=uuid4(),
        event_type="RECONCILIATION_RESULT_RECORDED",
        schema_version=1,
        event_time=event_time,
        correlation_id=correlation_id,
        producer=producer,
        business_key=business_key,
        payload=payload,
    )


def build_processing_event_envelope(
    *,
    event_type: str,
    failed_work_id: UUID,
    business_key: str,
    source_topic: str,
    source_event_id: UUID | None,
    common_payment_reference: str | None,
    reconciliation_period: date | None,
    status: FailedWorkStatus,
    is_retryable: bool,
    attempt_count: int,
    failure_code: str,
    failure_reason: str,
    actor: str,
    correlation_id: UUID,
    event_time: datetime,
    service_name: str = PRODUCER_NAME,
) -> EventEnvelope[dict[str, Any]]:
    """Build a `processing-events` envelope matching Section 5.6."""
    payload: dict[str, Any] = {
        "failed_work_id": str(failed_work_id),
        "service_name": service_name,
        "source_topic": source_topic,
        "source_event_id": str(source_event_id) if source_event_id is not None else None,
        "common_payment_reference": common_payment_reference,
        "reconciliation_period": (
            reconciliation_period.isoformat() if reconciliation_period is not None else None
        ),
        "status": status.value,
        "is_retryable": is_retryable,
        "attempt_count": attempt_count,
        "failure_code": failure_code,
        "failure_reason": failure_reason,
        "actor": actor,
    }
    return EventEnvelope[dict[str, Any]](
        event_id=uuid4(),
        event_type=event_type,
        schema_version=1,
        event_time=event_time,
        correlation_id=correlation_id,
        producer=service_name,
        business_key=business_key,
        payload=payload,
    )
