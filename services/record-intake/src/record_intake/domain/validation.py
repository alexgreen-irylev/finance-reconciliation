"""Pure validation and canonical hashing for `source-payment-records`."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from platform_common.types import AwareDatetime, PositiveDecimalAmount, to_moscow_date
from pydantic import TypeAdapter, ValidationError

from record_intake.domain.models import (
    IntakeOutcomeType,
    IntakeValidationResult,
    SourceSystem,
    ValidatedSourceRecord,
)

_MAX_IDENTIFIER_LENGTH = 128
_MAX_RAW_TEXT_LENGTH = 4096
_SUPPORTED_SOURCES = frozenset(member.value for member in SourceSystem)

_UUID_ADAPTER: TypeAdapter[UUID] = TypeAdapter(UUID)
_AWARE_DT_ADAPTER: TypeAdapter[datetime] = TypeAdapter(AwareDatetime)
_POSITIVE_AMOUNT_ADAPTER: TypeAdapter[Decimal] = TypeAdapter(PositiveDecimalAmount)


def _normalize_utc_iso(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat()


def compute_canonical_payload_hash(
    *,
    source_system: SourceSystem,
    source_record_id: str,
    common_payment_reference: str,
    reconciliation_period: date,
    amount: Decimal,
    currency: str,
    occurrence_time: datetime,
    source_produced_time: datetime,
) -> str:
    """Compute SHA-256 hex digest over normalized canonical record fields."""
    canonical = {
        "source_system": source_system.value,
        "source_record_id": source_record_id,
        "common_payment_reference": common_payment_reference,
        "reconciliation_period": reconciliation_period.isoformat(),
        "amount": f"{amount:.2f}",
        "currency": currency,
        "occurrence_time": _normalize_utc_iso(occurrence_time),
        "source_produced_time": _normalize_utc_iso(source_produced_time),
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _try_parse_uuid(value: Any) -> UUID | None:
    if value is None or isinstance(value, bool | int | float):
        return None
    try:
        return _UUID_ADAPTER.validate_python(value)
    except ValidationError:
        return None


def _try_extract_trimmed_str(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    return stripped if stripped else None


def _validate_identifier(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    if not stripped or len(stripped) > _MAX_IDENTIFIER_LENGTH:
        return None
    return stripped


def _try_parse_aware_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    try:
        return _AWARE_DT_ADAPTER.validate_python(value)
    except ValidationError:
        return None


def _reject(
    *,
    outcome: IntakeOutcomeType,
    reason_code: str,
    reason_message: str,
    source_event_id: UUID | None,
    correlation_id: UUID,
    source_system: str | None,
    source_record_id: str | None,
    common_payment_reference: str | None,
    reconciliation_period: date | None,
    raw_payload: dict[str, Any],
) -> IntakeValidationResult:
    return IntakeValidationResult(
        is_valid=False,
        record=None,
        outcome=outcome,
        reason_code=reason_code,
        reason_message=reason_message,
        source_event_id=source_event_id,
        correlation_id=correlation_id,
        source_system=source_system,
        source_record_id=source_record_id,
        common_payment_reference=common_payment_reference,
        reconciliation_period=reconciliation_period,
        raw_payload=raw_payload,
    )


def validate_raw_source_record(raw_bytes: bytes) -> IntakeValidationResult:
    """Validate raw UTF-8 JSON bytes from `source-payment-records`.

    Never raises for malformed or invalid input; always returns a structured
    `IntakeValidationResult` so callers persist an audit/outcome record.
    """
    try:
        decoded_text = raw_bytes.decode("utf-8")
        parsed = json.loads(decoded_text)
    except (UnicodeDecodeError, json.JSONDecodeError):
        safe_text = raw_bytes.decode("utf-8", errors="replace")[:_MAX_RAW_TEXT_LENGTH]
        return _reject(
            outcome=IntakeOutcomeType.REJECTED_INVALID,
            reason_code="MALFORMED_JSON",
            reason_message="message body is not valid UTF-8 JSON",
            source_event_id=None,
            correlation_id=uuid4(),
            source_system=None,
            source_record_id=None,
            common_payment_reference=None,
            reconciliation_period=None,
            raw_payload={"raw_error": "invalid_json", "raw_text": safe_text},
        )

    if not isinstance(parsed, dict):
        return _reject(
            outcome=IntakeOutcomeType.REJECTED_INVALID,
            reason_code="MALFORMED_JSON",
            reason_message="message body must be a JSON object",
            source_event_id=None,
            correlation_id=uuid4(),
            source_system=None,
            source_record_id=None,
            common_payment_reference=None,
            reconciliation_period=None,
            raw_payload={
                "raw_error": "non_object_json",
                "raw_value": repr(parsed)[:_MAX_RAW_TEXT_LENGTH],
            },
        )

    source_event_id = _try_parse_uuid(parsed.get("event_id"))
    parsed_correlation_id = _try_parse_uuid(parsed.get("correlation_id"))
    correlation_id = parsed_correlation_id if parsed_correlation_id is not None else uuid4()

    raw_source_system = _try_extract_trimmed_str(parsed.get("source_system"))
    raw_source_record_id = _try_extract_trimmed_str(parsed.get("source_record_id"))
    raw_payment_ref = _try_extract_trimmed_str(parsed.get("common_payment_reference"))

    parsed_occurrence = _try_parse_aware_datetime(parsed.get("occurrence_time"))
    reconciliation_period = (
        to_moscow_date(parsed_occurrence) if parsed_occurrence is not None else None
    )

    if raw_source_system is not None and raw_source_system not in _SUPPORTED_SOURCES:
        return _reject(
            outcome=IntakeOutcomeType.REJECTED_UNSUPPORTED_SOURCE,
            reason_code="UNSUPPORTED_SOURCE_SYSTEM",
            reason_message=f"unsupported source_system: {raw_source_system!r}",
            source_event_id=source_event_id,
            correlation_id=correlation_id,
            source_system=raw_source_system,
            source_record_id=raw_source_record_id,
            common_payment_reference=raw_payment_ref,
            reconciliation_period=reconciliation_period,
            raw_payload=parsed,
        )

    if raw_source_system is None:
        return _reject(
            outcome=IntakeOutcomeType.REJECTED_INVALID,
            reason_code="MISSING_SOURCE_SYSTEM",
            reason_message="source_system is required and must be 'PPS' or 'OMS'",
            source_event_id=source_event_id,
            correlation_id=correlation_id,
            source_system=None,
            source_record_id=raw_source_record_id,
            common_payment_reference=raw_payment_ref,
            reconciliation_period=reconciliation_period,
            raw_payload=parsed,
        )

    if source_event_id is None:
        return _reject(
            outcome=IntakeOutcomeType.REJECTED_INVALID,
            reason_code="INVALID_EVENT_ID",
            reason_message="event_id must be a valid UUID string",
            source_event_id=None,
            correlation_id=correlation_id,
            source_system=raw_source_system,
            source_record_id=raw_source_record_id,
            common_payment_reference=raw_payment_ref,
            reconciliation_period=reconciliation_period,
            raw_payload=parsed,
        )

    if parsed_correlation_id is None:
        return _reject(
            outcome=IntakeOutcomeType.REJECTED_INVALID,
            reason_code="INVALID_CORRELATION_ID",
            reason_message="correlation_id must be a valid UUID string",
            source_event_id=source_event_id,
            correlation_id=correlation_id,
            source_system=raw_source_system,
            source_record_id=raw_source_record_id,
            common_payment_reference=raw_payment_ref,
            reconciliation_period=reconciliation_period,
            raw_payload=parsed,
        )

    source_record_id = _validate_identifier(parsed.get("source_record_id"))
    if source_record_id is None:
        return _reject(
            outcome=IntakeOutcomeType.REJECTED_INVALID,
            reason_code="INVALID_SOURCE_RECORD_ID",
            reason_message="source_record_id must be a non-empty string up to 128 characters",
            source_event_id=source_event_id,
            correlation_id=correlation_id,
            source_system=raw_source_system,
            source_record_id=raw_source_record_id,
            common_payment_reference=raw_payment_ref,
            reconciliation_period=reconciliation_period,
            raw_payload=parsed,
        )

    common_payment_reference = _validate_identifier(parsed.get("common_payment_reference"))
    if common_payment_reference is None:
        return _reject(
            outcome=IntakeOutcomeType.REJECTED_INVALID,
            reason_code="INVALID_COMMON_PAYMENT_REFERENCE",
            reason_message=(
                "common_payment_reference must be a non-empty string up to 128 characters"
            ),
            source_event_id=source_event_id,
            correlation_id=correlation_id,
            source_system=raw_source_system,
            source_record_id=source_record_id,
            common_payment_reference=raw_payment_ref,
            reconciliation_period=reconciliation_period,
            raw_payload=parsed,
        )

    try:
        amount = _POSITIVE_AMOUNT_ADAPTER.validate_python(parsed.get("amount"))
    except ValidationError:
        return _reject(
            outcome=IntakeOutcomeType.REJECTED_INVALID,
            reason_code="INVALID_AMOUNT",
            reason_message="amount must be positive with at most two decimal places",
            source_event_id=source_event_id,
            correlation_id=correlation_id,
            source_system=raw_source_system,
            source_record_id=source_record_id,
            common_payment_reference=common_payment_reference,
            reconciliation_period=reconciliation_period,
            raw_payload=parsed,
        )

    currency = parsed.get("currency")
    if not isinstance(currency, str) or currency != "RUB":
        return _reject(
            outcome=IntakeOutcomeType.REJECTED_INVALID,
            reason_code="INVALID_CURRENCY",
            reason_message="currency must be 'RUB'",
            source_event_id=source_event_id,
            correlation_id=correlation_id,
            source_system=raw_source_system,
            source_record_id=source_record_id,
            common_payment_reference=common_payment_reference,
            reconciliation_period=reconciliation_period,
            raw_payload=parsed,
        )

    if parsed_occurrence is None:
        return _reject(
            outcome=IntakeOutcomeType.REJECTED_INVALID,
            reason_code="INVALID_OCCURRENCE_TIME",
            reason_message="occurrence_time must be a timezone-aware ISO-8601 timestamp",
            source_event_id=source_event_id,
            correlation_id=correlation_id,
            source_system=raw_source_system,
            source_record_id=source_record_id,
            common_payment_reference=common_payment_reference,
            reconciliation_period=None,
            raw_payload=parsed,
        )

    parsed_produced = _try_parse_aware_datetime(parsed.get("source_produced_time"))
    if parsed_produced is None:
        return _reject(
            outcome=IntakeOutcomeType.REJECTED_INVALID,
            reason_code="INVALID_SOURCE_PRODUCED_TIME",
            reason_message="source_produced_time must be a timezone-aware ISO-8601 timestamp",
            source_event_id=source_event_id,
            correlation_id=correlation_id,
            source_system=raw_source_system,
            source_record_id=source_record_id,
            common_payment_reference=common_payment_reference,
            reconciliation_period=reconciliation_period,
            raw_payload=parsed,
        )

    source_enum = SourceSystem(raw_source_system)
    period = to_moscow_date(parsed_occurrence)
    payload_hash = compute_canonical_payload_hash(
        source_system=source_enum,
        source_record_id=source_record_id,
        common_payment_reference=common_payment_reference,
        reconciliation_period=period,
        amount=amount,
        currency=currency,
        occurrence_time=parsed_occurrence,
        source_produced_time=parsed_produced,
    )

    record = ValidatedSourceRecord(
        source_event_id=source_event_id,
        correlation_id=correlation_id,
        source_system=source_enum,
        source_record_id=source_record_id,
        common_payment_reference=common_payment_reference,
        reconciliation_period=period,
        amount=amount,
        currency=currency,
        occurrence_time=parsed_occurrence,
        source_produced_time=parsed_produced,
        canonical_payload_hash=payload_hash,
    )

    return IntakeValidationResult(
        is_valid=True,
        record=record,
        outcome=None,
        reason_code=None,
        reason_message=None,
        source_event_id=source_event_id,
        correlation_id=correlation_id,
        source_system=source_enum.value,
        source_record_id=source_record_id,
        common_payment_reference=common_payment_reference,
        reconciliation_period=period,
        raw_payload=parsed,
    )
