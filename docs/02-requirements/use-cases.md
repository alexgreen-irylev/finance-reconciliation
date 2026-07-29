# Use Cases

## Financial Reconciliation Platform

These scenarios define the minimum end-to-end acceptance coverage. Detailed
behavior is in the
[Functional Requirements](functional-requirements.md).

## UC-001: Accept a Valid Source Record

**Actor:** PPS or OMS
**Flow:** Submit a record → validate it → confirm its identity is new → preserve
the original values and receipt time → make it eligible for reconciliation.

Invalid records are rejected with a retained reason. Reusing an accepted
identity with different values is an identity conflict.

**Outcome:** Exactly one auditable accepted record exists.
**Requirements:** FR-001–FR-006, FR-020

## UC-002: Handle Repeated Delivery

**Actor:** PPS or OMS
**Flow:** Redeliver an identical accepted record → recognize its identity →
return a successful idempotent outcome.

**Outcome:** No additional source record, payment group, result, discrepancy,
or statistics count is created.
**Requirements:** FR-004, FR-020, FR-021

## UC-003: Reconcile Matching Records

**Actor:** PPS or OMS
**Flow:** Accept one equivalent record from each source → group them → compare
amounts → store `MATCHED` → update statistics.

**Outcome:** The result references both records and its applied rule; no
discrepancy is open.
**Requirements:** FR-006–FR-008, FR-015–FR-017

## UC-004: Detect an Amount Mismatch

**Actor:** PPS or OMS
**Flow:** Accept equivalent PPS and OMS records with unequal amounts → store
`AMOUNT_MISMATCH` → open a discrepancy → update statistics.

**Outcome:** The result exposes both records and amounts; discrepancy status is
`OPEN`.
**Requirements:** FR-007, FR-009, FR-015–FR-018

## UC-005: Detect a Missing Counterpart and Process a Late Record

**Actors:** Source system and system clock
**Flow:** Accept one record → store `WAITING` → pass the deadline → store
`MISSING` and open a discrepancy. If the counterpart arrives later,
recalculate to `MATCHED`, `AMOUNT_MISMATCH`, or `DUPLICATE`.

**Outcome:** Earlier results remain auditable. A late match makes the
discrepancy historical; a new discrepant result may reopen a resolved
investigation.
**Requirements:** FR-010, FR-011, FR-013, FR-014, FR-020

## UC-006: Detect a Duplicate

**Actor:** PPS or OMS
**Flow:** Accept multiple distinct same-source records in one payment group →
apply duplicate precedence → store `DUPLICATE` → open a discrepancy.

**Outcome:** The result identifies all involved records and the duplicated
source. Repeated delivery remains distinct from a duplicate.
**Requirements:** FR-004, FR-012, FR-013, FR-017

## UC-007: Review Results and Statistics

**Actor:** Financial operations specialist
**Flow:** Select a period → view result and investigation counts → filter
results → open details with records, comparison values, rules, deadline, and
history.

An empty filter result is not an error. Unauthenticated access is denied.

**Requirements:** FR-015–FR-017, FR-019

## UC-008: Investigate and Resolve a Discrepancy

**Actor:** Financial operations specialist
**Flow:** Open a discrepancy → start investigation → select a resolution
category and enter a comment → store `RESOLVED` with actor and time.

Missing resolution data is rejected. New discrepant evidence may produce
`REOPENED`; a new match makes the case historical. Manual actions never change
source data or the automated result.

**Requirements:** FR-018–FR-020

## UC-009: Retry Failed Processing

**Actor:** System operator or automated recovery
**Flow:** Record a transient failure → retry processing → skip completed
idempotent work → finish the outstanding work.

**Outcome:** One accepted record and one current payment-group result remain;
failure and recovery are observable.
**Requirements:** FR-006, FR-021; NFR-REL-001–NFR-REL-005

## Acceptance Matrix

| Scenario | Current result | Discrepancy |
|---|---|---|
| One record before deadline | `WAITING` | None |
| One record after deadline | `MISSING` | `OPEN` |
| Equivalent records, equal amounts | `MATCHED` | None |
| Equivalent records, unequal amounts | `AMOUNT_MISMATCH` | `OPEN` |
| Multiple same-source records in one group | `DUPLICATE` | `OPEN` |
| Identical delivery repeated | Unchanged | Unchanged |
| Equal counterpart arrives after missing | `MATCHED` | Historical only |
| Unequal counterpart arrives after missing | `AMOUNT_MISMATCH` | Open or reopened |
| Retry after transient failure | Same as uninterrupted processing | No duplicate |
