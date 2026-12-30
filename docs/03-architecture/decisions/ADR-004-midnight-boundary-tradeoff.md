# ADR-004: Strict Calendar-Day Partitioning and Midnight Boundary Trade-off

## Status
Accepted

## Date
2026-12-27

## Context
Business rules `BRULE-003` and `BRULE-008` define:
- **Payment equivalence:** Two records from different sources represent the same payment when their `common_payment_reference` and `reconciliation_period` are equal.
- **Reconciliation period:** A calendar day in the `Europe/Moscow` time zone (`UTC+3`), with a reconciliation deadline 24 hours after that day ends.

For Kafka partitioning to guarantee per-group ordering (`system-design.md` Section 4), `accepted-source-records` must be keyed by `(common_payment_reference, reconciliation_period)` *before* `Reconciliation Service` consumes it.

At the same time, real-world payment systems often exhibit minor clock skew or processing delays across midnight: e.g., PPS records `occurrence_time = 2026-12-27T23:59:58+03:00` while OMS records `2026-12-28T00:00:02+03:00` for the same payment.

## Decision
1. **`Record Intake Service` derives `reconciliation_period` deterministically at acceptance time.**
   - Upon validating an incoming source record (`FR-003`), `Record Intake Service` converts the timezone-aware `occurrence_time` to `Europe/Moscow` and extracts the calendar date (`YYYY-MM-DD`) as `reconciliation_period`.
   - `reconciliation_period` is persisted alongside the immutable accepted record and used to form the Kafka message key `(common_payment_reference, reconciliation_period)` when publishing to `accepted-source-records`.
2. **Accept strict calendar-day grouping as an explicit MVP trade-off.**
   - Records with identical `common_payment_reference` whose `occurrence_time` falls on opposite sides of `00:00:00 Europe/Moscow` are placed into **two different payment groups** and will produce two `MISSING` discrepancies after their respective deadlines.
   - Cross-day matching windows (e.g., matching by `common_payment_reference` alone or applying a ±N-minute midnight tolerance window) are **intentionally out of scope for MVP** so that partitioning remains deterministic, stateless at intake, and aligned with `BRULE-003` and `BRULE-008`.

## Alternatives Considered

### Partition and match by `common_payment_reference` only (ignore calendar day)
- **Pros:** Eliminates midnight boundary false `MISSING` discrepancies completely.
- **Cons:** Contradicts `BRULE-003` and `FR-007` (which explicitly require period equality), and complicates period-bounded reporting if a reference is ever reused across distant dates.
- **Rejected for MVP:** Changes existing approved business rules; revisit if `OQ-001`/`OQ-002` in the BRD confirm globally unique references in a real source system.

### Cross-day tolerance window (check previous/next day in Reconciliation)
- **Pros:** Handles clock skew around midnight while preserving calendar-day periods.
- **Cons:** Breaks single-partition locality (records for day `D` and day `D+1` land on different Kafka partitions), requiring cross-partition lookups or partitioning strictly by `common_payment_reference` and adding complex window-merging state.
- **Rejected for MVP:** Disproportionate complexity for an educational MVP.

## Consequences
- `Record Intake Service` must reject timestamps lacking timezone/offset information (`FR-003`: unambiguous timestamps).
- `Reconciliation Service` stays cleanly partitioned by `(common_payment_reference, reconciliation_period)` with no cross-partition queries.
- The midnight split edge case is explicitly documented rather than discovered as a surprise bug; if the platform evolves past MVP, keying by `common_payment_reference` with a tolerance rule can supersede this ADR.
