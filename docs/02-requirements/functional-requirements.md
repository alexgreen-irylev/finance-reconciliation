# Functional Requirements
## Financial Reconciliation Platform — MVP

| Field | Value |
|---|---|
| Status | Baselined for MVP |
| Version | 1.1 |
| Last updated | 2026-07-28 |

## 1. Purpose

This document translates the MVP business requirements into observable system
behavior. Business terms and rules are defined in the Business Requirements
Document (BRD).

## 2. Actors

- Payment Provider System (PPS)
- Order Management System (OMS)
- Financial operations specialist

The source systems are simulated in the MVP.

## 3. Source Record Processing

### FR-001: Receive a Payment Provider record

The system shall accept a payment record identified as originating from PPS.

**Acceptance criteria**

- The record includes a source record ID, common payment reference, amount,
  occurrence time, and source-produced time.
- The system records its source as PPS.
- The caller receives an accepted or rejected outcome.

### FR-002: Receive an Order Management System record

The system shall accept a payment record identified as originating from OMS.

**Acceptance criteria**

- The record includes the same required business attributes as a PPS record.
- The system records its source as OMS.
- The caller receives an accepted or rejected outcome.

### FR-003: Validate a source record

The system shall validate a record before accepting it for reconciliation.

**Acceptance criteria**

- Required attributes must be present.
- Source and source record ID must be valid non-empty values.
- The common payment reference must be non-empty.
- The amount must be greater than zero, expressed in RUB, and have no more than
  two decimal places.
- Timestamps must use an unambiguous date-time representation.
- A rejected record does not participate in reconciliation.
- The rejection reason and receipt time are retained and can be inspected.

### FR-004: Handle repeated delivery idempotently

The system shall use the combination of source and source record ID as the
source-record identity.

**Acceptance criteria**

- Re-delivery of an identical accepted record returns a successful idempotent
  outcome.
- Re-delivery does not create another source record, result, discrepancy, or
  statistics count.
- If the same identity is delivered with different business values, the new
  version is rejected as an identity conflict and the accepted record remains
  unchanged.

### FR-005: Preserve accepted source data

The system shall retain every accepted source record without allowing its
original values to be edited.

**Acceptance criteria**

- The stored record contains its original business values and receipt time.
- Reconciliation and resolution actions cannot overwrite source values.
- A source correction must be represented by a new source record identity.

## 4. Automated Reconciliation

### FR-006: Start reconciliation automatically

The system shall evaluate an accepted record without requiring a specialist to
start reconciliation manually.

**Acceptance criteria**

- Evaluation begins after a new valid record is accepted.
- A transient failure leaves the record eligible for retry.

### FR-007: Identify equivalent records

The system shall identify PPS and OMS records with the same common payment
reference and reconciliation period as representing the same payment.

**Acceptance criteria**

- Matching is deterministic and uses the fixed MVP equivalence rule.
- Records with different common payment references or reconciliation periods
  are not matched.

### FR-008: Produce a matched result

The system shall produce `MATCHED` when exactly one PPS record and one OMS
record have the same common payment reference and reconciliation period and
have equal amounts.

**Acceptance criteria**

- The result references both source records.
- The applied rule and comparison values are available for inspection.
- No discrepancy is opened.

### FR-009: Produce an amount-mismatch discrepancy

The system shall produce `AMOUNT_MISMATCH` when equivalent PPS and OMS records
have different amounts.

**Acceptance criteria**

- The result references both records and their amounts.
- An open discrepancy is created or maintained for the result.

### FR-010: Wait for a counterpart

The system shall produce the intermediate state `WAITING` when a valid record
has no counterpart and its reconciliation deadline has not passed.

**Acceptance criteria**

- `WAITING` is not included in discrepancy counts.
- The record remains eligible for reconciliation when a counterpart arrives.
- The deadline is visible with the result.

### FR-011: Produce a missing-counterpart discrepancy

The system shall produce `MISSING` when no equivalent record from the other
source has arrived by the reconciliation deadline.

**Acceptance criteria**

- The result identifies which source contains the present record and which
  source is missing.
- An open discrepancy is created or maintained.
- The result is not produced before the deadline.

### FR-012: Produce a duplicate discrepancy

The system shall produce `DUPLICATE` when one source contains at least two
distinct accepted records with the same common payment reference in the same
reconciliation period.

**Acceptance criteria**

- The result references all known records involved in the duplicate group.
- Repeated delivery of the same source-record identity is not classified as a
  duplicate.
- An open discrepancy is created or maintained.

### FR-013: Recalculate after new evidence

The system shall recalculate the current result when a newly accepted record
affects an existing payment group.

**Acceptance criteria**

- A late counterpart can change `MISSING` to `MATCHED`,
  `AMOUNT_MISMATCH`, or `DUPLICATE`.
- An additional distinct record can change a previous result to `DUPLICATE`.
- The previous result remains in result history.
- If the recalculated result is `MATCHED`, the previous discrepancy remains
  available in history but is no longer an active discrepancy.
- If the recalculated result is still a discrepancy and invalidates a completed
  investigation, its investigation status changes to `REOPENED`.

### FR-014: Evaluate reconciliation deadlines

The system shall evaluate waiting payment groups when their deadlines pass,
even if no new source record arrives.

**Acceptance criteria**

- The period is a calendar day in `Europe/Moscow`.
- The deadline is 24 hours after the end of the payment day.
- Eligible `WAITING` results transition to `MISSING`.

## 5. Result Review and Resolution

### FR-015: View reconciliation statistics

The system shall show statistics for a selected reconciliation period.

**Acceptance criteria**

- Counts are available for `WAITING`, `MATCHED`, `MISSING`,
  `AMOUNT_MISMATCH`, and `DUPLICATE`.
- Discrepancy counts are available by investigation status.
- Counts are derived from current results and do not double-count a payment
  group.

### FR-016: Search reconciliation results

The system shall allow a specialist to list and filter current results.

**Acceptance criteria**

- Results can be filtered by period, result type, investigation status, source,
  and common payment reference.
- Each list item links to result details.

### FR-017: View result details

The system shall show the information required to explain a result.

**Acceptance criteria**

- Details include the current result, reconciliation period, deadline, related
  source records, compared values, applied rules, and result history.
- For rejected records or processing failures, the relevant reason is visible
  in an operational view.

### FR-018: Manage discrepancy investigation

The system shall allow a specialist to manage the investigation status of a
discrepancy.

**Acceptance criteria**

- A specialist can change `OPEN` or `REOPENED` to `IN_REVIEW`.
- A specialist can resolve an `OPEN`, `REOPENED`, or `IN_REVIEW`
  discrepancy by choosing a resolution category and entering a comment.
- Every action records the specialist identity and time.
- Resolving a discrepancy does not modify source records or the automated
  reconciliation result.

### FR-019: Authenticate the specialist

The system shall require an authenticated specialist identity for access to
results and discrepancy actions.

**Acceptance criteria**

- Anonymous access to financial results is denied.
- The authenticated identity is attached to manual audit actions.
- User registration and role administration are not provided by the MVP.

## 6. Audit and Recovery

### FR-020: Preserve audit history

The system shall retain an append-only history of significant actions.

**Acceptance criteria**

- History covers receipt, acceptance, rejection, repeated delivery, result
  creation, result transition, investigation transition, and resolution.
- Each entry contains an event type, time, subject identifier, and responsible
  system or user.
- History can be retrieved for a payment group or discrepancy.

### FR-021: Retry failed processing safely

The system shall allow an accepted record whose processing failed to be
processed again.

**Acceptance criteria**

- A retry does not create duplicate accepted records or duplicate current
  results.
- A successfully completed step can be repeated without changing the correct
  business outcome.
- The failure and later successful retry remain observable.

## 7. Traceability

| Business requirement | Functional requirements |
|---|---|
| BR-001 Collect records | FR-001, FR-002, FR-005 |
| BR-002 Validate records | FR-003 |
| BR-003 Prevent repeated-delivery side effects | FR-004 |
| BR-004 Reconcile records | FR-006, FR-007, FR-008, FR-014 |
| BR-005 Classify outcomes | FR-008–FR-012 |
| BR-006 Support late-arriving records | FR-010, FR-011, FR-013, FR-014 |
| BR-007 Present results and statistics | FR-015–FR-017 |
| BR-008 Resolve discrepancies | FR-018, FR-019 |
| BR-009 Preserve audit history | FR-017, FR-020 |
| BR-010 Recover from processing failure | FR-021 |
