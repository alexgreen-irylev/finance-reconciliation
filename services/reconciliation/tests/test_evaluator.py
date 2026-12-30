"""Pure unit tests for `reconciliation.domain.evaluator`."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from reconciliation.domain.evaluator import compute_deadline, evaluate_payment_group
from reconciliation.domain.models import GroupSourceRecord, ResultType, SourceSystem

MSK = ZoneInfo("Europe/Moscow")
PERIOD = date(2026, 12, 27)
DEADLINE = datetime(2026, 12, 29, 0, 0, 0, tzinfo=MSK)


def _rec(
    source: SourceSystem,
    source_record_id: str,
    amount: str = "1500.00",
) -> GroupSourceRecord:
    ts = datetime(2026, 12, 27, 14, 30, 0, tzinfo=MSK)
    return GroupSourceRecord(
        accepted_record_id=uuid4(),
        source_system=source,
        source_record_id=source_record_id,
        amount=Decimal(amount),
        currency="RUB",
        occurrence_time=ts,
        source_produced_time=ts,
        receipt_time=ts,
    )


def test_compute_deadline_is_period_plus_two_days_moscow_midnight() -> None:
    dl = compute_deadline(PERIOD)
    assert dl == DEADLINE
    assert dl.utcoffset() == timedelta(hours=3)


def test_waiting_before_deadline() -> None:
    res = evaluate_payment_group(
        [_rec(SourceSystem.PPS, "pps-1")],
        reconciliation_period=PERIOD,
        evaluated_at=DEADLINE - timedelta(seconds=1),
    )
    assert res.result_type == ResultType.WAITING
    assert res.comparison is None
    assert res.present_sources == (SourceSystem.PPS,)
    assert res.missing_sources == (SourceSystem.OMS,)
    assert res.duplicated_sources == ()


def test_missing_at_and_after_deadline() -> None:
    res_at = evaluate_payment_group(
        [_rec(SourceSystem.OMS, "oms-1")],
        reconciliation_period=PERIOD,
        evaluated_at=DEADLINE,
    )
    assert res_at.result_type == ResultType.MISSING
    assert res_at.comparison is None
    assert res_at.present_sources == (SourceSystem.OMS,)
    assert res_at.missing_sources == (SourceSystem.PPS,)

    res_after = evaluate_payment_group(
        [_rec(SourceSystem.PPS, "pps-1")],
        reconciliation_period=PERIOD,
        evaluated_at=DEADLINE + timedelta(hours=5),
    )
    assert res_after.result_type == ResultType.MISSING


def test_matched_equal_amounts() -> None:
    res = evaluate_payment_group(
        [_rec(SourceSystem.PPS, "pps-1", "1500.00"), _rec(SourceSystem.OMS, "oms-1", "1500.00")],
        reconciliation_period=PERIOD,
        evaluated_at=DEADLINE - timedelta(hours=1),
    )
    assert res.result_type == ResultType.MATCHED
    assert res.comparison is not None
    assert res.comparison.pps_amount == Decimal("1500.00")
    assert res.comparison.oms_amount == Decimal("1500.00")
    assert res.comparison.amount_difference == Decimal("0.00")
    assert res.comparison.currency == "RUB"


def test_amount_mismatch_unequal_amounts() -> None:
    res = evaluate_payment_group(
        [_rec(SourceSystem.PPS, "pps-1", "1500.00"), _rec(SourceSystem.OMS, "oms-1", "1450.00")],
        reconciliation_period=PERIOD,
        evaluated_at=DEADLINE - timedelta(hours=1),
    )
    assert res.result_type == ResultType.AMOUNT_MISMATCH
    assert res.comparison is not None
    assert res.comparison.amount_difference == Decimal("50.00")


def test_duplicate_takes_precedence_over_match_and_mismatch() -> None:
    res = evaluate_payment_group(
        [
            _rec(SourceSystem.PPS, "pps-1", "1500.00"),
            _rec(SourceSystem.PPS, "pps-2", "1500.00"),
            _rec(SourceSystem.OMS, "oms-1", "1500.00"),
        ],
        reconciliation_period=PERIOD,
        evaluated_at=DEADLINE - timedelta(hours=1),
    )
    assert res.result_type == ResultType.DUPLICATE
    assert res.comparison is None
    assert res.duplicated_sources == (SourceSystem.PPS,)


def test_late_arrivals_after_deadline() -> None:
    after = DEADLINE + timedelta(hours=2)

    matched = evaluate_payment_group(
        [_rec(SourceSystem.PPS, "pps-1", "200.00"), _rec(SourceSystem.OMS, "oms-1", "200.00")],
        reconciliation_period=PERIOD,
        evaluated_at=after,
    )
    assert matched.result_type == ResultType.MATCHED

    mismatch = evaluate_payment_group(
        [_rec(SourceSystem.PPS, "pps-1", "200.00"), _rec(SourceSystem.OMS, "oms-1", "199.50")],
        reconciliation_period=PERIOD,
        evaluated_at=after,
    )
    assert mismatch.result_type == ResultType.AMOUNT_MISMATCH

    dup = evaluate_payment_group(
        [_rec(SourceSystem.PPS, "pps-1", "200.00"), _rec(SourceSystem.PPS, "pps-2", "200.00")],
        reconciliation_period=PERIOD,
        evaluated_at=after,
    )
    assert dup.result_type == ResultType.DUPLICATE


def test_rejects_empty_records_and_naive_timestamp() -> None:
    with pytest.raises(ValueError, match="zero source records"):
        evaluate_payment_group([], reconciliation_period=PERIOD, evaluated_at=DEADLINE)

    naive = datetime(2026, 12, 28, 12, 0, 0)
    with pytest.raises(ValueError, match="timezone-aware"):
        evaluate_payment_group(
            [_rec(SourceSystem.PPS, "pps-1")],
            reconciliation_period=PERIOD,
            evaluated_at=naive,
        )
