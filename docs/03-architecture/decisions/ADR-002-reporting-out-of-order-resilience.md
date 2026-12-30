# ADR-002: Out-of-Order Cross-Topic Resilience in Reporting

## Status
Accepted

## Date
2026-12-27

## Context
`Reporting Service` builds the specialist read model (current results, detail views, history, and period statistics per `FR-015`–`FR-017`) by consuming five different Kafka topics:
- `record-intake-outcomes`
- `accepted-source-records`
- `reconciliation-results`
- `discrepancy-events`
- `processing-events`

Kafka guarantees message ordering **only within a single partition of a single topic**. It makes **no ordering guarantee across different topics**. Even when events share the same business key `(common_payment_reference, reconciliation_period)`, `Reporting Service` can consume a `discrepancy-events` (`OPEN`) message *before* it has consumed the corresponding `reconciliation-results` or `accepted-source-records` message (for example, during consumer lag, rebalances, or restarts).

Similarly, `Audit Service` consumes all topics and cannot assume arrival order equals business occurrence order.

## Decision
1. **Include monotonic version numbers and self-contained evidence snapshots in `reconciliation-results`.**
   Every `reconciliation-results` event includes:
   - `result_version` (strictly increasing integer per payment group, generated in `Reconciliation DB`);
   - `reconciliation_period`, `common_payment_reference`, `result_type`, `deadline`, `rule_version`, `evaluated_at`, and `explanation`;
   - a compact summary snapshot of the involved source records (source, `source_record_id`, amount, `occurrence_time`).
2. **Design `Reporting DB` projections for order-independent upserts.**
   - Current group views are keyed by `(common_payment_reference, reconciliation_period)` and updated via **conditional upserts**:
     - `reconciliation-results` updates the reconciliation columns only when `incoming.result_version > stored.result_version` (preventing stale replays from overwriting newer state).
     - `discrepancy-events` upserts the discrepancy columns using its own monotonic `discrepancy_version` without requiring the reconciliation columns to already exist (a partial placeholder row is created if `discrepancy-events` arrives first, and merged when `reconciliation-results` arrives).
   - Period statistics (`FR-015`) are computed from the current-state projection (counting each payment group once) or maintained in transactional sync with those conditional upserts so repeated deliveries and late/out-of-order events never double-count.
3. **Keep `Audit Service` append-only and order by `event_time`.**
   - `Audit Service` stores every event keyed by unique `event_id` with both `event_time` (producer timestamp with timezone) and `ingested_at`.
   - Timeline queries sort by `event_time` (with `result_version` / `ingested_at` as deterministic tie-breakers) instead of relying on Kafka arrival order.

## Alternatives Considered

### Rely on Kafka topic arrival order and fail/retry when parent rows are missing
- **Pros:** Simpler `INSERT`/`UPDATE` logic in `Reporting`.
- **Cons:** Causes unnecessary retry storms, head-of-line blocking, or dead-letter noise whenever one consumer partition lags slightly behind another topic.
- **Rejected:** Fragile under real Kafka behavior and restarts (`NFR-REC-002`).

### Merge all platform events into a single Kafka topic
- **Pros:** Guarantees single-partition ordering for all events sharing the same payment-group key.
- **Cons:** Couples unrelated event schemas, mixes intake records (keyed by source identity) with group events (keyed by payment group), and breaks independent topic retention and access control.
- **Rejected:** Undermines microservice decoupling and topic-level permissions defined in `system-design.md`.

## Consequences
- `Reporting Service` never fails merely because `discrepancy-events` or `reconciliation-results` arrived ahead of `accepted-source-records`.
- `reconciliation-results` payloads are slightly larger because they include a compact evidence snapshot, which also simplifies detail queries (`FR-017`).
- Both `Reconciliation` and `Discrepancy` must maintain monotonic version counters per aggregate and include them in every emitted event.
