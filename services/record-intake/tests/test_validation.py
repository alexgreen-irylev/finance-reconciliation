"""Unit tests for pure source record validation and canonical hashing."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from record_intake.domain.models import IntakeOutcomeType, SourceSystem
from record_intake.domain.validation import (
    compute_canonical_payload_hash,
    validate_raw_source_record,
)


def _valid_payload(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "event_id": str(uuid4()),
        "schema_version": 1,
        "correlation_id": str(uuid4()),
        "source_system": "PPS",
        "source_record_id": "pps-tx-1001",
        "common_payment_reference": "PAY-2026-0001",
        "amount": "1500.00",
        "currency": "RUB",
        "occurrence_time": "2026-12-27T14:29:50+03:00",
        "source_produced_time": "2026-12-27T14:29:52+03:00",
    }
    base.update(overrides)
    return base


def _encode(payload: dict[str, object]) -> bytes:
    return json.dumps(payload).encode("utf-8")


@pytest.mark.parametrize("source_system", ["PPS", "OMS"])
def test_valid_source_records(source_system: str) -> None:
    payload = _valid_payload(source_system=source_system)
    result = validate_raw_source_record(_encode(payload))

    assert result.is_valid is True
    assert result.record is not None
    assert result.outcome is None
    assert result.record.source_system == SourceSystem(source_system)
    assert result.record.amount == Decimal("1500.00")
    assert result.record.currency == "RUB"
    assert result.record.reconciliation_period == date(2026, 12, 27)
    assert len(result.record.canonical_payload_hash) == 64


def test_moscow_midnight_boundary() -> None:
    # 20:59:59Z == 23:59:59+03:00 -> 2026-12-27
    before = validate_raw_source_record(
        _encode(_valid_payload(occurrence_time="2026-12-27T20:59:59Z"))
    )
    # 21:00:00Z == 00:00:00+03:00 -> 2026-12-28
    after = validate_raw_source_record(
        _encode(_valid_payload(occurrence_time="2026-12-27T21:00:00Z"))
    )

    assert before.is_valid is True
    assert before.record is not None
    assert before.record.reconciliation_period == date(2026, 12, 27)

    assert after.is_valid is True
    assert after.record is not None
    assert after.record.reconciliation_period == date(2026, 12, 28)


def test_canonical_hash_timezone_equivalence() -> None:
    msk = timezone(timedelta(hours=3))
    t_utc = datetime(2026, 12, 27, 11, 29, 50, tzinfo=UTC)
    t_msk = datetime(2026, 12, 27, 14, 29, 50, tzinfo=msk)

    h1 = compute_canonical_payload_hash(
        source_system=SourceSystem.PPS,
        source_record_id="pps-1",
        common_payment_reference="PAY-1",
        reconciliation_period=date(2026, 12, 27),
        amount=Decimal("100.50"),
        currency="RUB",
        occurrence_time=t_utc,
        source_produced_time=t_utc,
    )
    h2 = compute_canonical_payload_hash(
        source_system=SourceSystem.PPS,
        source_record_id="pps-1",
        common_payment_reference="PAY-1",
        reconciliation_period=date(2026, 12, 27),
        amount=Decimal("100.50"),
        currency="RUB",
        occurrence_time=t_msk,
        source_produced_time=t_msk,
    )
    assert h1 == h2


@pytest.mark.parametrize("bad_amount", [1500.0, 1500, "-10.00", "0.00", "10.123", "abc", None])
def test_invalid_amounts_rejected(bad_amount: object) -> None:
    result = validate_raw_source_record(_encode(_valid_payload(amount=bad_amount)))

    assert result.is_valid is False
    assert result.record is None
    assert result.outcome == IntakeOutcomeType.REJECTED_INVALID
    assert result.reason_code == "INVALID_AMOUNT"


def test_naive_occurrence_time_rejected() -> None:
    result = validate_raw_source_record(
        _encode(_valid_payload(occurrence_time="2026-12-27T14:29:50"))
    )

    assert result.is_valid is False
    assert result.outcome == IntakeOutcomeType.REJECTED_INVALID
    assert result.reason_code == "INVALID_OCCURRENCE_TIME"
    assert result.reconciliation_period is None


def test_naive_source_produced_time_rejected() -> None:
    result = validate_raw_source_record(
        _encode(_valid_payload(source_produced_time="2026-12-27T14:29:52"))
    )

    assert result.is_valid is False
    assert result.outcome == IntakeOutcomeType.REJECTED_INVALID
    assert result.reason_code == "INVALID_SOURCE_PRODUCED_TIME"


def test_unsupported_source_system_rejected() -> None:
    result = validate_raw_source_record(_encode(_valid_payload(source_system="ERP")))

    assert result.is_valid is False
    assert result.outcome == IntakeOutcomeType.REJECTED_UNSUPPORTED_SOURCE
    assert result.reason_code == "UNSUPPORTED_SOURCE_SYSTEM"
    assert result.source_system == "ERP"


def test_malformed_json_never_raises() -> None:
    result = validate_raw_source_record(b"{not valid json")

    assert result.is_valid is False
    assert result.outcome == IntakeOutcomeType.REJECTED_INVALID
    assert result.reason_code == "MALFORMED_JSON"
    assert result.raw_payload["raw_error"] == "invalid_json"
    assert "not valid json" in result.raw_payload["raw_text"]


def test_empty_identifiers_rejected() -> None:
    r1 = validate_raw_source_record(_encode(_valid_payload(source_record_id="   ")))
    r2 = validate_raw_source_record(_encode(_valid_payload(common_payment_reference="")))

    assert r1.is_valid is False
    assert r1.reason_code == "INVALID_SOURCE_RECORD_ID"
    assert r2.is_valid is False
    assert r2.reason_code == "INVALID_COMMON_PAYMENT_REFERENCE"


def test_invalid_currency_rejected() -> None:
    result = validate_raw_source_record(_encode(_valid_payload(currency="USD")))

    assert result.is_valid is False
    assert result.outcome == IntakeOutcomeType.REJECTED_INVALID
    assert result.reason_code == "INVALID_CURRENCY"
