# ADR-003: Concurrency Control Between Specialist Resolutions and Late Records

## Status
Accepted

## Date
2026-12-27

## Context
`Discrepancy Service` mutates the same discrepancy aggregate from **two independent paths**:
1. **Asynchronous Kafka events** from `reconciliation-results` (opening a discrepancy, marking it historical when a late counterpart produces `MATCHED`, or reopening a resolved discrepancy when a new discrepant result arrives).
2. **Synchronous HTTPS commands** from specialists via `API Gateway` (moving `OPEN`/`REOPENED` → `IN_REVIEW`, or resolving a discrepancy with a category and comment).

This creates a classic race condition documented in `UC-008` flows `7a` and `7b`: a specialist may open a `MISSING` discrepancy, spend several minutes investigating, and click **Resolve** right after a late counterpart has already arrived and changed the payment group to `MATCHED` (or `AMOUNT_MISMATCH` / `DUPLICATE`). Without concurrency control, the specialist's stale HTTP request could overwrite a newer state or record a resolution against an obsolete discrepancy.

## Decision
1. **Track both `latest_result_version` and row-level optimistic locking `version` on each discrepancy.**
   - Every discrepancy row in `Discrepancy DB` stores:
     - `is_active` (boolean; `false` means historical after a `MATCHED` result, keeping the prior resolution record intact);
     - `investigation_status` (`OPEN`, `IN_REVIEW`, `RESOLVED`, `REOPENED`);
     - `latest_result_version` (monotonic version from `Reconciliation Service`, see [ADR-002](ADR-002-reporting-out-of-order-resilience.md));
     - `version` (integer optimistic lock incremented on every mutation of the discrepancy row).
2. **Require `expected_version` (or HTTP `If-Match` ETag) on specialist write commands.**
   - When the UI fetches a discrepancy, it receives `version`.
   - When the specialist submits a status transition or resolution, the service executes a conditional update inside a single database transaction:
     `UPDATE discrepancies SET ... , version = version + 1 WHERE id = :id AND version = :expected_version AND is_active = true`.
   - If zero rows are updated:
     - If `is_active = false`: reject with `409 Conflict` (`DISCREPANCY_NOW_HISTORICAL`) per `UC-008` `7a`—the UI refreshes and shows the new `MATCHED` result.
     - If `version != expected_version`: reject with `409 Conflict` (`CONCURRENT_MODIFICATION`)—the UI reloads the latest discrepancy state (e.g., `REOPENED` or updated by another specialist) before allowing retry.
3. **Define deterministic Kafka transition rules when `reconciliation-results` arrives.**
   - Ignore any event where `incoming.result_version <= stored.latest_result_version` (idempotent against out-of-order or redelivered events).
   - If `incoming.result_type == MATCHED`: set `is_active = false` (historical), update `latest_result_version`, increment `version`, preserve any existing resolution history, and emit `discrepancy-events` (`DISCREPANCY_HISTORICAL`).
   - If `incoming.result_type` is discrepant (`MISSING`, `AMOUNT_MISMATCH`, `DUPLICATE`):
     - No discrepancy exists → create `OPEN` (`is_active = true`).
     - Active discrepancy is `OPEN` or `IN_REVIEW` → keep active, update `latest_result_version` and result type, increment `version`.
     - Discrepancy was `RESOLVED` or historical (`is_active = false`) → set `is_active = true`, transition to `REOPENED` (`UC-008` `7b`), retain prior resolution in history, increment `version`, and emit `discrepancy-events` (`DISCREPANCY_REOPENED`).

## Alternatives Considered

### Last-write-wins without version checks
- **Pros:** Slightly simpler API (no `expected_version` field).
- **Cons:** Silently allows a stale specialist resolution to overwrite a `MATCHED` or `REOPENED` state, violating `UC-008` `7a`, `7b`, and the failure guarantee.
- **Rejected:** Unsafe for financial investigation integrity.

### Distributed locking (e.g., Redis locks across Reconciliation and Discrepancy)
- **Pros:** Attempts to serialize Kafka and HTTP operations globally.
- **Cons:** Introduces an extra infrastructure dependency (Redis), brittle lock timeouts, and coupling between services, while still failing to prevent a user from submitting a form that was already stale in their browser.
- **Rejected:** Database-level optimistic locking + monotonic `result_version` solves both the backend race and the stale-UI problem cleanly with zero extra infrastructure.

## Consequences
- All Discrepancy HTTP write endpoints accept `expected_version` (or `If-Match`) and handle `409 Conflict` cleanly in the Web UI.
- Specialist actions and Kafka reconciliation updates remain strictly serialized per discrepancy row inside PostgreSQL transactions.
- Prior resolutions are never overwritten; they remain stored in an append-only discrepancy history table.
