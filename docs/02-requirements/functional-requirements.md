# Functional Requirements

## Financial Reconciliation Platform

This document defines system's functional requirements. Business requirements are in the
[BRD](../01-product/business%20requirements%20document.md); terminology is
in [Terms and Definitions](../01-product/terms-and-definitions.md).

The MVP accepts records from PPS and OMS. Other sources are outside its scope.

## 1. Source Record Processing

| ID | Requirement | Acceptance criteria |
|---|---|---|
| FR-001 | Accept a PPS payment record. | Records from PPS are being applied and contain all the required attributes (source record ID, common payment reference, amount, occurrence time, and source-produced time). |
| FR-002 | Accept an OMS payment record. | Records from OMS are being applied and contain the same required attributes as PPS. |
| FR-003 | Validate a record before reconciliation. | Require non-empty identifiers, positive RUB amount with at most two decimal places and unambiguous timestamps. Retain rejection reason and receipt time; do not reconcile rejected input. |
| FR-004 | Handle repeated delivery idempotently using source and source record ID as identity. | Identical redelivery succeeds without creating business data or changing statistics. Reject the same identity with different values and preserve the accepted record. |
| FR-005 | Preserve accepted source data. | Store original values and receipt time; prevent their modifying; represent corrections with a new identity (with a new source-record identifier). |

## 2. Automated Reconciliation

| ID | Requirement | Acceptance criteria |
|---|---|---|
| FR-006 | Reconcile automatically after accepting a valid record. | No manual trigger is required. |
| FR-007 | Group records by common payment reference and reconciliation period. | Matching of records is deterministic (the same result with the same input records); records with a different reference or period are not equivalent. |
| FR-008 | Produce `MATCHED` for exactly one equivalent PPS record and one OMS record with equal amounts. | Reference both records and expose comparison and applied rule; open no discrepancy. |
| FR-009 | Produce `AMOUNT_MISMATCH` for equivalent records with unequal amounts. | Reference both records and amounts; create or maintain an open discrepancy. |
| FR-010 | Produce `WAITING` when a counterpart is absent before the deadline. | Do not count it as a discrepancy; show the deadline; reconcile again when evidence arrives. |
| FR-011 | Produce `MISSING` when a counterpart is absent at the deadline. | Identify present and missing sources; do not produce it early; create or maintain an open discrepancy. |
| FR-012 | Produce `DUPLICATE` when a source has multiple distinct records in one payment group. | Reference all involved records; exclude repeated delivery; create or maintain an open discrepancy. |
| FR-013 | Recalculate when new evidence changes a payment group. | Retain prior results. A late record may produce `MATCHED`, `AMOUNT_MISMATCH`, or `DUPLICATE`. A matched result makes the previous discrepancy historical; a new discrepant result may reopen a completed investigation. |
| FR-014 | Evaluate waiting groups when their deadlines pass without requiring new input. | Use calendar days in `Europe/Moscow`; the deadline is 24 hours after the payment day ends; transition eligible groups from `WAITING` to `MISSING`. |

## 3. Review and Resolution

| ID | Requirement | Acceptance criteria |
|---|---|---|
| FR-015 | Show statistics for a selected reconciliation period. | Count current results by type and discrepancies by investigation status; count each payment group once. |
| FR-016 | List and filter current results. | Filter by period, result type, investigation status, source, and common payment reference. Link each item to details (?) |
| FR-017 | Explain a result. | Show current result, period, deadline, source records, compared values, applied rules, history, rejection or failure reasons. |
| FR-018 | Manage discrepancy investigations. | Allow `OPEN` or `REOPENED` → `IN_REVIEW`; resolve `OPEN`, `REOPENED`, or `IN_REVIEW` with category and comment; record actor and time; do not modify source data or automated results. |

## 4. Audit and Recovery

| ID | Requirement | Acceptance criteria |
|---|---|---|
| FR-019 | Authenticate specialists. | Deny anonymous access to results and actions; attach identity to audit actions (registration and role administration might be added on future development stages). |
| FR-020 | Preserve (maintain) append-only audit history. | Cover receipt, acceptance, rejection, redelivery, result changes, investigation changes, and resolution. Record event type, time, subject, and actor. |
| FR-021 | Failed reconciliation processing remains eligible for safe retry. | Failed process relaunches by authorized user action. Do not duplicate accepted records or current results; repeating completed steps does not change the correct outcome; retain failure and recovery evidence. |

## 5. Traceability

| Business requirement | Functional requirements |
|---|---|
| BR-001 Collect records | FR-001, FR-002, FR-005, FR-020 |
| BR-002 Validate records | FR-003 |
| BR-003 Prevent repeated-delivery side effects | FR-004 |
| BR-004 Reconcile records | FR-006, FR-007, FR-008, FR-014 |
| BR-005 Classify outcomes | FR-008–FR-012 |
| BR-006 Support late-arriving records | FR-010, FR-011, FR-013, FR-014 |
| BR-007 Present results and statistics | FR-015–FR-017 |
| BR-008 Resolve discrepancies | FR-017, FR-018 |
| BR-009 Preserve audit history | FR-017, FR-020 |
| BR-010 Recover from processing failure | FR-021 |
