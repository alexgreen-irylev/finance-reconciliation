# ADR-001: Retry Routing and Dead-Letter Recovery Ownership

## Status
Accepted

## Date
2026-12-27

## Context
`FR-021` and `UC-009` require that failed reconciliation processing remains visible and safely retryable by an authorized operator without duplicating business data or launching concurrent duplicate retries (`UC-009` flows `1a`, `4a`, `4b`, `4c`, `7a`).

In the initial system diagram, the API Gateway routed only to `Reporting` and `Discrepancy`. Without clear ownership of Dead-Letter Topic (DLT) records and retry execution, an operator cannot safely inspect retry eligibility, prevent two concurrent retry clicks on the same failure, or re-trigger processing inside the failing service's transactional boundary.

## Decision
1. **Owning service manages its failed-work state and retry execution.**
   When `Reconciliation Service` exhausts transient retries for an incoming event or deadline job, it:
   - publishes the failed message with metadata and failure reason to its dead-letter topic (`accepted-source-records.dlt`);
   - persists a failed-work record in `Reconciliation DB` with status `FAILED_ELIGIBLE` (or `FAILED_NON_RETRYABLE` for permanent contract errors), original payload reference, failure reason, and attempt count;
   - emits a `processing-events` (`PROCESSING_FAILED`) event via its outbox so `Reporting` and `Audit` make the failure visible.
2. **API Gateway routes authorized retry commands directly to the owning service.**
   - Operators view failed work in `Reporting Service` (read model).
   - Operators submit retry commands via `API Gateway -> Reconciliation Service` (`POST /api/reconciliation/retries/{failed_work_id}`).
   - The gateway and service verify operator authorization (`UC-009` `1a`).
3. **Atomic state transition prevents concurrent or obsolete retries.**
   Inside a single database transaction, `Reconciliation Service` checks the failed-work row:
   - If `COMPLETED`: return `200`/`409` indicating work already succeeded (`UC-009` `4a`).
   - If `FAILED_NON_RETRYABLE`: return `422` explaining why it cannot be retried (`UC-009` `4b`).
   - If `RETRY_IN_PROGRESS`: return `409 Conflict` without starting duplicate work (`UC-009` `4c`).
   - If `FAILED_ELIGIBLE`: atomically transition to `RETRY_IN_PROGRESS`, re-run reconciliation idempotently using the stored evidence, transition to `COMPLETED` (or back to `FAILED_ELIGIBLE` on error), and emit `processing-events` (`RETRY_STARTED`, `RETRY_SUCCEEDED`, or `RETRY_FAILED`).

The same contract can be adopted by other processing services (`Intake`, `Discrepancy`) if they add manual retry endpoints later.

## Alternatives Considered

### Let Reporting Service replay messages directly from the DLT to Kafka
- **Pros:** Keeps `API Gateway` connected only to `Reporting` and `Discrepancy`.
- **Cons:** Breaks bounded-context ownership (`Reporting` is a read model, not a processing orchestrator); cannot atomically prevent concurrent retries (`UC-009` `4c`) or check whether the owning service already completed the work (`4a`).
- **Rejected:** Violates single-owner consistency and makes race-free retry locking difficult.

### Dedicated Recovery / Replay Microservice
- **Pros:** Centralizes DLT inspection and replay across all services.
- **Cons:** Adds another deployable service and database for MVP while still needing per-service eligibility checks and idempotency contracts.
- **Rejected:** Over-engineered for the MVP; owning services already hold the authoritative state needed to validate and execute retries.

## Consequences
- `API Gateway` adds a route to `Reconciliation Service` for authorized retry commands.
- `Reconciliation DB` includes a `failed_work` table with explicit state transitions (`FAILED_ELIGIBLE` → `RETRY_IN_PROGRESS` → `COMPLETED` / `FAILED_ELIGIBLE`).
- Every requirement in `UC-009` (authorization, idempotent replay, concurrency guard, and full audit trail) is enforceable with simple database transactions.
