"""Unit tests for strict Decimal amount and timezone-aware datetime helpers."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from platform_common.types import (
    MOSCOW_TZ,
    AwareDatetime,
    DecimalAmount,
    PositiveDecimalAmount,
    start_of_day_in_tz,
    to_moscow_date,
)
from pydantic import BaseModel, ValidationError


class _PositiveAmountModel(BaseModel):
    amount: PositiveDecimalAmount


class _SignedAmountModel(BaseModel):
    amount: DecimalAmount


class _TimestampModel(BaseModel):
    event_time: AwareDatetime


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1500.00", Decimal("1500.00")),
        ("10", Decimal("10.00")),
        ("10.5", Decimal("10.50")),
        (Decimal("0.01"), Decimal("0.01")),
        (Decimal("125.4"), Decimal("125.40")),
    ],
)
def test_positive_decimal_accepts_valid_values(raw: str | Decimal, expected: Decimal) -> None:
    model = _PositiveAmountModel(amount=raw)
    assert model.amount == expected
    assert model.model_dump(mode="json") == {"amount": f"{expected:.2f}"}


@pytest.mark.parametrize(
    "invalid",
    [
        1500.0,
        10.5,
        100,
        True,
        False,
        None,
        "0",
        "0.00",
        "-1.00",
        Decimal("0"),
        Decimal("-5.00"),
        "10.123",
        "10.500",
        "NaN",
        "Infinity",
        "-Infinity",
        "1e2",
        "10000000000000000.00",
        "",
        "   ",
        "abc",
    ],
)
def test_positive_decimal_rejects_invalid_values(invalid: Any) -> None:
    with pytest.raises(ValidationError):
        _PositiveAmountModel(amount=invalid)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("0.00", Decimal("0.00")),
        ("-50.00", Decimal("-50.00")),
        ("50.00", Decimal("50.00")),
    ],
)
def test_signed_decimal_accepts_zero_and_negative(raw: str, expected: Decimal) -> None:
    model = _SignedAmountModel(amount=raw)
    assert model.amount == expected


@pytest.mark.parametrize("invalid", [12.34, True, "1.234", "1e2"])
def test_signed_decimal_rejects_invalid_values(invalid: Any) -> None:
    with pytest.raises(ValidationError):
        _SignedAmountModel(amount=invalid)


def test_aware_datetime_accepts_timezone_aware_inputs() -> None:
    m1 = _TimestampModel(event_time="2026-12-27T14:30:00+03:00")
    assert m1.event_time.utcoffset() == timedelta(hours=3)

    m2 = _TimestampModel(event_time="2026-12-27T11:30:00Z")
    assert m2.event_time.utcoffset() == timedelta(0)

    m3 = _TimestampModel(event_time=datetime(2026, 12, 27, 14, 30, tzinfo=UTC))
    assert m3.event_time.tzinfo is not None


@pytest.mark.parametrize(
    "invalid",
    [
        datetime(2026, 12, 27, 14, 30),
        "2026-12-27T14:30:00",
        1735309800,
        1735309800.5,
        True,
    ],
)
def test_aware_datetime_rejects_naive_and_numeric_inputs(invalid: Any) -> None:
    with pytest.raises(ValidationError):
        _TimestampModel(event_time=invalid)


def test_moscow_date_conversion_respects_utc_plus_3() -> None:
    before_midnight_msk = datetime(2026, 12, 27, 20, 59, 59, tzinfo=UTC)
    after_midnight_msk = datetime(2026, 12, 27, 21, 30, 0, tzinfo=UTC)

    assert to_moscow_date(before_midnight_msk) == date(2026, 12, 27)
    assert to_moscow_date(after_midnight_msk) == date(2026, 12, 28)

    with pytest.raises(ValueError, match="timezone-aware"):
        to_moscow_date(datetime(2026, 12, 27, 12, 0))


def test_start_of_day_in_moscow_tz() -> None:
    result = start_of_day_in_tz(date(2026, 12, 29), MOSCOW_TZ)
    assert result.year == 2026
    assert result.month == 12
    assert result.day == 29
    assert result.hour == 0
    assert result.minute == 0
    assert result.utcoffset() == timedelta(hours=3)
