"""Domain models and enums for Record Intake Service."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID


class SourceSystem(StrEnum):
    """Supported upstream source systems for MVP."""

    PPS = "PPS"
    OMS = "OMS"


class IntakeOutcomeType(StrEnum):
    """Final intake classification matching docs/04-schemas/kafka-events.md."""

    ACCEPTED = "ACCEPTED"
    REJECTED_INVALID = "REJECTED_INVALID"
    REJECTED_UNSUPPORTED_SOURCE = "REJECTED_UNSUPPORTED_SOURCE"
    REDELIVERED_IDENTICAL = "REDELIVERED_IDENTICAL"
    REJECTED_CONFLICT = "REJECTED_CONFLICT"
    FAILED = "FAILED"


class IntakeEventType(StrEnum):
    """Kafka event types produced by Record Intake Service."""

    RECORD_ACCEPTED = "RECORD_ACCEPTED"
    RECORD_REJECTED = "RECORD_REJECTED"
    RECORD_REDELIVERED = "RECORD_REDELIVERED"
    RECORD_CONFLICT = "RECORD_CONFLICT"
    RECORD_INTAKE_FAILED = "RECORD_INTAKE_FAILED"
    SOURCE_RECORD_ACCEPTED = "SOURCE_RECORD_ACCEPTED"


@dataclass(frozen=True, slots=True)
class ValidatedSourceRecord:
    """Validated and normalized payment source record."""

    source_event_id: UUID
    correlation_id: UUID
    source_system: SourceSystem
    source_record_id: str
    common_payment_reference: str
    reconciliation_period: date
    amount: Decimal
    currency: str
    occurrence_time: datetime
    source_produced_time: datetime
    canonical_payload_hash: str


@dataclass(frozen=True, slots=True)
class IntakeValidationResult:
    """Result of validating a raw Kafka message from `source-payment-records`."""

    is_valid: bool
    record: ValidatedSourceRecord | None
    outcome: IntakeOutcomeType | None
    reason_code: str | None
    reason_message: str | None
    source_event_id: UUID | None
    correlation_id: UUID
    source_system: str | None
    source_record_id: str | None
    common_payment_reference: str | None
    reconciliation_period: date | None
    raw_payload: dict[str, Any]
