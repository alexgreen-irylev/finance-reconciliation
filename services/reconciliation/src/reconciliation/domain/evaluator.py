"""Pure, deterministic reconciliation evaluator (zero I/O)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from datetime import date, datetime, timedelta

from platform_common.types import MOSCOW_TZ, start_of_day_in_tz

from reconciliation.domain.models import (
    AmountComparison,
    EvaluationResult,
    GroupSourceRecord,
    ResultType,
    SourceSystem,
)

_ALL_SOURCES: tuple[SourceSystem, ...] = (SourceSystem.OMS, SourceSystem.PPS)


def compute_deadline(reconciliation_period: date) -> datetime:
    """Return midnight on `reconciliation_period + 2 days` in Europe/Moscow (`+03:00`)."""
    return start_of_day_in_tz(reconciliation_period + timedelta(days=2), MOSCOW_TZ)


def _ensure_aware(dt: datetime) -> None:
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("evaluated_at must be a timezone-aware datetime")


def evaluate_payment_group(
    records: Sequence[GroupSourceRecord],
    *,
    reconciliation_period: date,
    evaluated_at: datetime,
    rule_version: str = "mvp-v1",
) -> EvaluationResult:
    """Evaluate a payment group's accepted source records deterministically.

    Rule precedence:
    1. `DUPLICATE` if any source has >= 2 distinct `source_record_id`s.
    2. `MATCHED` / `AMOUNT_MISMATCH` if both PPS and OMS have exactly 1 record.
    3. `WAITING` if `evaluated_at < deadline_at`, else `MISSING` when only 1 source exists.
    """
    if not records:
        raise ValueError("Cannot evaluate a payment group with zero source records.")
    _ensure_aware(evaluated_at)

    deadline_at = compute_deadline(reconciliation_period)

    by_source: dict[SourceSystem, dict[str, GroupSourceRecord]] = defaultdict(dict)
    for rec in records:
        by_source[rec.source_system][rec.source_record_id] = rec

    present_sources = tuple(sorted(by_source.keys(), key=lambda s: s.value))
    missing_sources = tuple(s for s in _ALL_SOURCES if s not in by_source)
    duplicated_sources = tuple(
        sorted(
            (source for source, recs in by_source.items() if len(recs) >= 2),
            key=lambda s: s.value,
        )
    )

    # Rule 1: Duplicate takes highest precedence.
    if duplicated_sources:
        counts_desc = ", ".join(
            f"{source.value} ({len(by_source[source])} distinct records)"
            for source in duplicated_sources
        )
        return EvaluationResult(
            result_type=ResultType.DUPLICATE,
            rule_version=rule_version,
            deadline_at=deadline_at,
            evaluated_at=evaluated_at,
            explanation=f"Duplicate records detected for: {counts_desc}.",
            present_sources=present_sources,
            missing_sources=missing_sources,
            duplicated_sources=duplicated_sources,
            comparison=None,
        )

    # Rule 2: Exactly one PPS and one OMS record.
    if SourceSystem.PPS in by_source and SourceSystem.OMS in by_source:
        pps_rec = next(iter(by_source[SourceSystem.PPS].values()))
        oms_rec = next(iter(by_source[SourceSystem.OMS].values()))
        diff = abs(pps_rec.amount - oms_rec.amount)
        comparison = AmountComparison(
            pps_amount=pps_rec.amount,
            oms_amount=oms_rec.amount,
            amount_difference=diff,
            currency="RUB",
        )
        if pps_rec.amount == oms_rec.amount:
            return EvaluationResult(
                result_type=ResultType.MATCHED,
                rule_version=rule_version,
                deadline_at=deadline_at,
                evaluated_at=evaluated_at,
                explanation=(
                    f"PPS amount ({pps_rec.amount:.2f} RUB) matches "
                    f"OMS amount ({oms_rec.amount:.2f} RUB)."
                ),
                present_sources=present_sources,
                missing_sources=missing_sources,
                duplicated_sources=(),
                comparison=comparison,
            )
        return EvaluationResult(
            result_type=ResultType.AMOUNT_MISMATCH,
            rule_version=rule_version,
            deadline_at=deadline_at,
            evaluated_at=evaluated_at,
            explanation=(
                f"PPS amount ({pps_rec.amount:.2f} RUB) differs from "
                f"OMS amount ({oms_rec.amount:.2f} RUB)."
            ),
            present_sources=present_sources,
            missing_sources=missing_sources,
            duplicated_sources=(),
            comparison=comparison,
        )

    # Rule 3: Single source present -> WAITING before deadline, MISSING at/after deadline.
    present_label = present_sources[0].value
    missing_label = missing_sources[0].value
    if evaluated_at < deadline_at:
        return EvaluationResult(
            result_type=ResultType.WAITING,
            rule_version=rule_version,
            deadline_at=deadline_at,
            evaluated_at=evaluated_at,
            explanation=(
                f"Classified as WAITING ({present_label} received; "
                f"{missing_label} pending before deadline)."
            ),
            present_sources=present_sources,
            missing_sources=missing_sources,
            duplicated_sources=(),
            comparison=None,
        )

    return EvaluationResult(
        result_type=ResultType.MISSING,
        rule_version=rule_version,
        deadline_at=deadline_at,
        evaluated_at=evaluated_at,
        explanation=(
            f"Classified as MISSING ({present_label} received; "
            f"{missing_label} missing after deadline {deadline_at.isoformat()})."
        ),
        present_sources=present_sources,
        missing_sources=missing_sources,
        duplicated_sources=(),
        comparison=None,
    )
