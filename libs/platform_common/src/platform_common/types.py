"""Strict monetary Decimal and timezone-aware datetime types and helpers."""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any
from zoneinfo import ZoneInfo

from pydantic import AfterValidator, BeforeValidator, PlainSerializer

MOSCOW_TZ = ZoneInfo("Europe/Moscow")
TWO_DECIMAL_PLACES = Decimal("0.01")
MAX_NUMERIC_18_2 = Decimal("9999999999999999.99")


def _parse_strict_decimal(value: Any, *, require_positive: bool) -> Decimal:
    """Parse an exact Decimal from a Decimal or canonical decimal string.

    Explicitly rejects bool, float, int, NaN/Infinity, scientific notation,
    more than two fractional digits, and values outside NUMERIC(18, 2).
    """
    if isinstance(value, bool | float | int):
        raise ValueError("amount must be provided as a Decimal or decimal string, never float/int")

    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            raise ValueError("amount string must not be empty")
        if "e" in stripped or "E" in stripped:
            raise ValueError("scientific notation is not allowed for monetary amounts")
        try:
            parsed = Decimal(stripped)
        except InvalidOperation as exc:
            raise ValueError(f"invalid decimal amount: {value!r}") from exc
    elif isinstance(value, Decimal):
        parsed = value
    else:
        raise ValueError("amount must be provided as a Decimal or decimal string")

    if not parsed.is_finite():
        raise ValueError("amount must be finite")

    exponent = parsed.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -2:
        raise ValueError("amount must have at most two decimal places")

    if abs(parsed) > MAX_NUMERIC_18_2:
        raise ValueError("amount exceeds NUMERIC(18, 2) range")

    if require_positive and parsed <= Decimal("0"):
        raise ValueError("amount must be strictly positive")

    return parsed.quantize(TWO_DECIMAL_PLACES)


def _validate_positive_decimal(value: Any) -> Decimal:
    return _parse_strict_decimal(value, require_positive=True)


def _validate_decimal(value: Any) -> Decimal:
    return _parse_strict_decimal(value, require_positive=False)


def _serialize_decimal(value: Decimal) -> str:
    return f"{value:.2f}"


PositiveDecimalAmount = Annotated[
    Decimal,
    BeforeValidator(_validate_positive_decimal),
    PlainSerializer(_serialize_decimal, return_type=str, when_used="json"),
]

DecimalAmount = Annotated[
    Decimal,
    BeforeValidator(_validate_decimal),
    PlainSerializer(_serialize_decimal, return_type=str, when_used="json"),
]


def _reject_numeric_timestamp(value: Any) -> Any:
    if isinstance(value, bool | int | float):
        raise ValueError("timestamp must be an ISO-8601 string or timezone-aware datetime")
    return value


def _require_timezone_aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")
    return value


AwareDatetime = Annotated[
    datetime,
    BeforeValidator(_reject_numeric_timestamp),
    AfterValidator(_require_timezone_aware),
]


def utc_now() -> datetime:
    """Return the current timezone-aware UTC datetime."""
    return datetime.now(tz=UTC)


def to_timezone_date(dt: datetime, tz: ZoneInfo = MOSCOW_TZ) -> date:
    """Convert a timezone-aware datetime into a calendar date in the given zone."""
    _require_timezone_aware(dt)
    return dt.astimezone(tz).date()


def to_moscow_date(dt: datetime) -> date:
    """Convert a timezone-aware datetime into a Europe/Moscow calendar date."""
    return to_timezone_date(dt, MOSCOW_TZ)


def start_of_day_in_tz(day: date, tz: ZoneInfo = MOSCOW_TZ) -> datetime:
    """Return midnight (00:00:00) for the given calendar date in the given zone."""
    return datetime.combine(day, time.min, tzinfo=tz)
