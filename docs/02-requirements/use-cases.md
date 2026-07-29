# MVP Use Cases
## Financial Reconciliation Platform

| Field | Value |
|---|---|
| Status | Baselined for MVP |
| Version | 1.1 |
| Last updated | 2026-07-28 |

## 1. Purpose

These use cases describe the smallest end-to-end scenarios needed to validate
the MVP. They complement the functional requirements and provide a foundation
for acceptance and integration tests.

## 2. Common Preconditions

- PPS and OMS are recognized source systems.
- The MVP rule version is active.
- Amounts are positive RUB values with two-decimal precision.
- Reconciliation periods use calendar days in `Europe/Moscow`.
- The financial operations specialist has an authenticated identity for human
  use cases.

## UC-001: Accept a Valid Source Record

**Primary actor:** PPS or OMS  
**Goal:** Make a valid source observation available for reconciliation.

**Trigger:** A source submits a payment record.

**Main flow**

1. The source submits all required attributes.
2. The platform validates the record.
3. The platform determines that its source-record identity is new.
4. The platform stores the original source values and receipt time.
5. The platform confirms acceptance.
6. The platform makes the record eligible for reconciliation.

**Postconditions**

- Exactly one accepted source record exists for the identity.
- Receipt and acceptance are auditable.

**Alternative flows**

- If a required attribute is missing or invalid, the platform rejects the
  record, retains the reason, and does not reconcile it.
- If the identity already exists with different values, the platform rejects
  the new input as an identity conflict.

**Related requirements:** FR-001–FR-006, FR-020

## UC-002: Handle Repeated Delivery

**Primary actor:** PPS or OMS  
**Goal:** Safely handle delivery of an already accepted source record.

**Precondition:** A record with the same source and source record ID has already
been accepted.

**Main flow**

1. The source delivers the identical record again.
2. The platform recognizes the existing identity.
3. The platform verifies that the business values are identical.
4. The platform records or counts the repeated delivery.
5. The platform returns a successful idempotent outcome.

**Postconditions**

- No additional source record, payment group, result, or discrepancy exists.
- Reconciliation statistics are unchanged.

**Related requirements:** FR-004, FR-020, FR-021

## UC-003: Reconcile Matching Records

**Primary actor:** PPS or OMS  
**Goal:** Classify two consistent records as matched.

**Example input**

| Source | Source record ID | Payment reference | Amount |
|---|---|---|---:|
| PPS | PPS-1001 | PAY-001 | 1,000.00 RUB |
| OMS | OMS-501 | PAY-001 | 1,000.00 RUB |

**Main flow**

1. Both records are accepted.
2. The platform groups them by payment reference and period.
3. It verifies that exactly one record is present from each source.
4. It compares the amounts.
5. It stores `MATCHED` as the current result.
6. It updates the period statistics.

**Postconditions**

- The current result references both records.
- No discrepancy is open.
- The applied rule and comparison are visible in result details.

**Related requirements:** FR-006–FR-008, FR-015–FR-017

## UC-004: Detect an Amount Mismatch

**Primary actor:** PPS or OMS  
**Goal:** Identify equivalent records with inconsistent amounts.

**Example input**

| Source | Source record ID | Payment reference | Amount |
|---|---|---|---:|
| PPS | PPS-1002 | PAY-002 | 1,000.00 RUB |
| OMS | OMS-502 | PAY-002 | 900.00 RUB |

**Main flow**

1. Both records are accepted and grouped as the same payment.
2. The platform compares the amounts.
3. It stores `AMOUNT_MISMATCH`.
4. It opens a discrepancy.
5. It updates the period statistics.

**Postconditions**

- Both values and records are visible in the result explanation.
- The discrepancy has status `OPEN`.

**Related requirements:** FR-007, FR-009, FR-015–FR-018

## UC-005: Detect a Missing Counterpart and Process a Late Record

**Primary actors:** Source system, system clock  
**Goal:** Detect a missing record without permanently misclassifying late data.

**Main flow**

1. A valid PPS record is accepted without an OMS counterpart.
2. The platform stores `WAITING`.
3. The reconciliation deadline passes.
4. The platform evaluates the waiting group.
5. It stores `MISSING` and opens a discrepancy identifying OMS as missing.

**Late-arrival extension**

6. The OMS counterpart arrives after the deadline.
7. The platform accepts it and recalculates the group.
8. It stores `MATCHED` if amounts agree, or `AMOUNT_MISMATCH` if they differ.
9. The earlier `MISSING` result remains in history.
10. If the new result is `MATCHED`, the previous discrepancy remains in history
    but is no longer active.
11. If the new result is still a discrepancy and invalidates a completed
    investigation, the discrepancy becomes `REOPENED`.

**Postconditions**

- The current result reflects all accepted evidence.
- The late arrival and result transitions are auditable.

**Related requirements:** FR-010, FR-011, FR-013, FR-014, FR-020

## UC-006: Detect a Duplicate

**Primary actor:** PPS or OMS  
**Goal:** Identify multiple distinct records from one source for the same
payment.

**Example input**

| Source | Source record ID | Payment reference | Amount |
|---|---|---|---:|
| PPS | PPS-1003-A | PAY-003 | 500.00 RUB |
| PPS | PPS-1003-B | PAY-003 | 500.00 RUB |
| OMS | OMS-503 | PAY-003 | 500.00 RUB |

**Main flow**

1. The platform accepts the three distinct source records.
2. It groups them by payment reference and period.
3. It detects more than one PPS record.
4. Duplicate precedence is applied before amount comparison.
5. The platform stores `DUPLICATE` and opens a discrepancy.

**Postconditions**

- All involved records are visible.
- The result explains which source contains duplicates.
- This outcome is distinct from UC-002 repeated delivery.

**Related requirements:** FR-004, FR-012, FR-013, FR-017

## UC-007: Review Results and Statistics

**Primary actor:** Financial operations specialist  
**Goal:** Understand reconciliation performance and locate exceptions.

**Main flow**

1. The specialist opens reconciliation statistics.
2. The specialist selects a reconciliation period.
3. The platform shows counts by automated result and investigation status.
4. The specialist filters for open discrepancies.
5. The platform shows matching results.
6. The specialist opens a result.
7. The platform displays source records, comparison values, applied rules,
   deadline, and history.

**Alternative flows**

- If no results match the filters, the platform shows an empty result rather
  than an error.
- If the specialist is not authenticated, access is denied.

**Related requirements:** FR-015–FR-017, FR-019

## UC-008: Investigate and Resolve a Discrepancy

**Primary actor:** Financial operations specialist  
**Goal:** Record an explainable operational conclusion.

**Precondition:** An open or reopened discrepancy exists.

**Main flow**

1. The specialist opens discrepancy details.
2. The platform displays the current result, evidence, and history.
3. The specialist starts investigation.
4. The platform changes the status to `IN_REVIEW`.
5. The specialist investigates the source evidence.
6. The specialist chooses a resolution category and enters a comment.
7. The platform validates the required resolution data.
8. The platform changes the status to `RESOLVED`.
9. The platform records the actor and time.

**Alternative flows**

- If the category or comment is missing, the platform does not resolve the
  discrepancy and explains the validation problem.
- If automated evidence changes after resolution and the current result remains
  a discrepancy, the discrepancy transitions to `REOPENED`; the existing
  resolution remains in history.
- If the current result becomes `MATCHED`, the discrepancy remains in history
  but is no longer active.

**Postconditions**

- The resolution is auditable.
- Source records and the automated result are unchanged by the manual action.

**Related requirements:** FR-018–FR-020

## UC-009: Retry Failed Processing

**Primary actor:** System operator or automated recovery mechanism  
**Goal:** Complete processing after a transient failure without duplicating a
business outcome.

**Precondition:** A source record was accepted, but a later processing step
failed.

**Main flow**

1. The failure is recorded with an affected record and retryability category.
2. Processing is initiated again.
3. The platform recognizes already completed idempotent steps.
4. It completes the unfinished reconciliation work.
5. The platform records the successful retry.

**Postconditions**

- One accepted source record and one current payment-group result exist.
- Both the failure and recovery are observable.

**Related requirements:** FR-006, FR-021; NFR-REL-001–NFR-REL-005

## 3. Acceptance Scenario Matrix

| Scenario | Expected current result | Discrepancy status |
|---|---|---|
| One PPS record before deadline | `WAITING` | None |
| One PPS record after deadline | `MISSING` | `OPEN` |
| One record from each source, equal amounts | `MATCHED` | None |
| One record from each source, unequal amounts | `AMOUNT_MISMATCH` | `OPEN` |
| Two distinct PPS records for the same payment and period | `DUPLICATE` | `OPEN` |
| Identical delivery repeated | Existing result unchanged | Existing status unchanged |
| Equal counterpart arrives after missing | `MATCHED` | Historical case retained; no active discrepancy |
| Unequal counterpart arrives after missing | `AMOUNT_MISMATCH` | Existing case open or reopened |
| Retry after transient failure | Same result as uninterrupted processing | No duplicate case |
