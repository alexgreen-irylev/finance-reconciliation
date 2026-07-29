# Business Requirements Document
## Financial Reconciliation Platform — MVP

| Field | Value |
|---|---|
| Status | Baselined for MVP |
| Version | 1.1 |
| Owner | Ivan Rylev |
| Last updated | 2026-07-28 |

## 1. Purpose

This document defines the business need, scope, process, rules, and expected
outcomes of a Financial Reconciliation Platform.

The MVP is intended to demonstrate that payment records from two independent
systems can be collected, compared consistently, and presented to a financial
operations specialist for investigation. It is a learning product, not a production banking system.

## 2. Background and Business Problem

Organizations that receive payment information from external payment providers
and maintain their own internal payment records must verify that both systems
describe the same financial activity.

In a current process, specialists export records from both
systems and compare them manually in spreadsheets. This creates several
problems:

- financial losses may remain undetected when records are missing, duplicated,
  or incorrect;
- reconciliation consumes significant operational time;
- discrepancies are detected late;
- rules may be applied inconsistently by different specialists;
- investigation evidence is distributed across spreadsheets, email, and source
  systems;
- management reporting may be based on incomplete or inconsistent data;
- the amount of manual work grows with transaction volume.

## 3. Business Objectives

| ID | Objective |
|---|---|
| BO-001 | Reduce the manual effort required to compare payment records. |
| BO-002 | Detect missing, duplicated, and amount-mismatched payment records consistently. |
| BO-003 | Give financial operations specialists timely visibility into reconciliation results and unresolved discrepancies. |
| BO-004 | Preserve enough evidence to explain how a reconciliation result was produced and how a discrepancy was resolved. |

## 4. Stakeholders and Actors

### 4.1 Stakeholders

| Stakeholder | Interest |
|---|---|
| Business owner | Wants to reduce financial loss and operational cost and determine whether further product investment is justified. |
| Financial operations manager | Needs visibility into reconciliation outcomes and unresolved discrepancies. |
| Financial operations specialist | Needs to investigate exceptions without manually comparing every payment record. |
| Source-system owner | Needs rejected or missing source data to be visible and diagnosable. |
| Auditor or control function | Needs to reconstruct reconciliation and resolution decisions. This is a stakeholder for the MVP, not a direct system actor. |


## 5. Current Process (As-Is)

The current process is a representative assumption created for this pet
project. Actual processes vary between organizations.

### 5.1 Process Description

1. The Payment Provider produces a file containing payment records.
2. The OMS stores internal payment records in its database.
3. A financial operations specialist obtains exports from both systems.
4. The specialist combines the data in a spreadsheet.
5. The specialist searches for records that represent the same payment.
6. The specialist compares amounts and identifies missing or duplicated
   records.
7. The specialist investigates discrepancies using source systems and email.
8. The specialist records conclusions and prepares a management report.

```mermaid
flowchart TB
    PPS[Payment Provider System] -->|Payment file| OPS[Financial operations specialist]
    OMS[(OMS database)] -->|Payment export| OPS
    OPS --> PREPARE[Prepare spreadsheet]
    PREPARE --> COMPARE[Compare records manually]
    COMPARE --> RESULT{Result}
    RESULT -->|Matched| REPORT[Prepare report]
    RESULT -->|Discrepancy| INVESTIGATE[Investigate manually]
    INVESTIGATE --> RECORD[Record resolution]
    RECORD --> REPORT
    REPORT --> MANAGEMENT[Management]
```

## 6. Target Process (To-Be)

The target process automates routine comparison. Human involvement focuses on
investigating and resolving exceptions.

### 6.1 Process Description

1. PPS and OMS supply payment records to the platform.
2. The platform validates each record and identifies its source.
3. Repeated delivery of the same source record is handled idempotently.
4. The platform searches for a corresponding record from the other source.
5. It applies reconciliation rules.
6. It stores a matched result or creates a discrepancy.
7. It updates reconciliation statistics.
8. A specialist reviews discrepancies and records their resolution.
9. The platform retains the history of automated and manual decisions.

```mermaid
flowchart TB
    PPS[Payment Provider System] -->|Payment records| FRP[Financial Reconciliation Platform]
    OMS[Order Management System] -->|Payment records| FRP
    FRP --> VALIDATE[Validate and deduplicate delivery]
    VALIDATE --> RECONCILE[Apply MVP reconciliation rules]
    RECONCILE --> RESULT{Result}
    RESULT -->|Matched| MATCHED[Store matched result]
    RESULT -->|Missing, amount mismatch, or duplicate| DISCREPANCY[Create discrepancy]
    MATCHED --> STATS[Update statistics]
    DISCREPANCY --> STATS
    DISCREPANCY --> OPS[Financial operations specialist]
    OPS --> RESOLUTION[Record investigation and resolution]
```

### 6.2 Expected Improvements

- Routine comparison is automated.
- The same rules are applied to every record.
- Discrepancies are visible earlier.
- Specialists focus on exceptions instead of comparing all records.
- Results, evidence, and resolutions are stored in one place.
- Statistics are produced without manual calculation.

## 8. MVP Reconciliation Process

### 8.1 Trigger and Inputs

Processing begins when a payment record is received from either source.

Every source record contains (for the MVP):

- a source record identifier unique within its source;
- a common payment reference used by both sources;
- an amount (in RUB for MVP);
- the time the payment occurred.

### 8.2 Main Flow

1. Receive a source payment record.
2. Validate required attributes and formats.
3. Reject an invalid record and retain the rejection reason.
4. Detect whether the same source record was already accepted.
5. If it was already accepted, acknowledge the repeated delivery without
   creating new business data.
6. Store a new valid record without modifying the original values.
7. Search for records with the same payment reference.
8. Apply duplicate, equivalence, and amount comparison rules.
9. Store the result and its supporting source records.
10. If a counterpart has not arrived, wait until the reconciliation deadline
    before classifying the record as missing.
11. Make discrepancies available to the financial operations specialist.
12. Retain every result transition and manual resolution action.

### 8.3 Completion

The automated comparison is complete when a result has been stored for the
relevant records. A discrepancy workflow is complete when a specialist records
a resolution. A later source record may cause the automated result to be
recalculated, but the earlier result remains in the audit history.

## 9. Business Requirements

### BR-001: Collect source payment records

The platform must receive and retain payment records (from PPS and OMS in MVP) while preserving their source and original values.

**Business value:** Enables comparison of records held by independent systems.

### BR-002: Validate source records

The platform must identify invalid records and make the rejection reason
visible. Invalid data must not disappear silently or participate in
reconciliation.

**Business value:** Prevents incorrect input from producing misleading results.

### BR-003: Prevent repeated-delivery side effects

Receiving the same source record more than once must not create additional
payment records, discrepancies, or statistics.

**Business value:** Makes automated ingestion reliable when delivery is
repeated.

### BR-004: Reconcile payment records

The platform must automatically apply the reconcile rules to payment records.

**Business value:** Replaces routine manual comparison with a consistent
process.

### BR-005: Classify reconciliation outcomes

The platform must classify outcomes as matched, missing counterpart, amount
mismatch, or duplicate.

**Business value:** Directs operational attention to the type of problem found.

### BR-006: Support late-arriving records

The platform must wait for the defined reconciliation deadline before
classifying a counterpart as missing. If a record arrives later, the platform
must recalculate the result and retain the previous classification in history.

**Business value:** Reduces false missing discrepancies without hiding late
source delivery.

### BR-007: Present results and statistics

The platform must allow a specialist to view and search reconciliation results,
discrepancies, and summary counts for a reconciliation period.

**Business value:** Provides timely operational visibility.

### BR-008: Resolve discrepancies

The platform must allow a specialist to start an investigation and record a
resolution category and comment for a discrepancy.

**Business value:** Keeps investigation outcomes alongside reconciliation
evidence.

### BR-009: Preserve audit history

The platform must retain source-record processing, reconciliation result
transitions, and discrepancy resolution actions.

**Business value:** Makes automated and manual decisions explainable.

### BR-010: Recover from processing failure

A transient technical failure must not silently lose an accepted record.
Processing must be safely retryable without changing a previously correct
business outcome.

**Business value:** Prevents technical failures from creating financial blind
spots.

## 10. Business Rules

### BRULE-001: Source-record identity

A source record is uniquely identified by the combination of `source system`
and `source record identifier`.

### BRULE-002: Repeated delivery

Receiving the same source-record identity more than once is repeated delivery,
not a duplicate-payment discrepancy.

### BRULE-003: Payment equivalence

Two records from different sources represent the same payment when their common
payment references and reconciliation periods are equal.

### BRULE-004: Amount equality

Equivalent records match when their amounts in RUB are equal exactly to two
decimal places.

### BRULE-005: Amount mismatch

Equivalent records produce an amount-mismatch discrepancy when
their amounts differ.

### BRULE-006: Duplicate payment records

Two or more distinct records from the same source with the same common payment
reference in the same reconciliation period produce a duplicate discrepancy.

### BRULE-007: Missing counterpart

A valid record produces a missing-counterpart discrepancy when no equivalent
record from the other source has arrived by the reconciliation deadline.

### BRULE-008: Reconciliation period and deadline

The system uses calendar days in the `Europe/Moscow` time zone. The reconciliation
deadline is 24 hours after the end of the calendar day in which the payment
occurred.

### BRULE-009: Late counterpart

When a counterpart arrives after a missing result, the platform recalculates
the current result as matched, amount mismatch, or duplicate. The previous
missing result remains in history.

### BRULE-010: Source-data immutability

An accepted source record is not edited. A correction must arrive as a new,
distinct source record. This assumption might need refinement for a production
system.

## 11. Reconciliation and Discrepancy Lifecycle

### 11.1 Reconciliation Result Statuses

- `WAITING` — a valid record has no counterpart, but its deadline has not
  passed;
- `MATCHED` — one record from each source is equivalent and amounts are equal;
- `MISSING` — a counterpart is absent after the deadline;
- `AMOUNT_MISMATCH` — equivalent records contain different amounts;
- `DUPLICATE` — a source contains multiple distinct records for the same
  payment reference and period.

`WAITING` is an intermediate state and is not counted as a discrepancy.

### 11.2 Discrepancy Status switching

```mermaid
stateDiagram-v2
    [*] --> Open
    Open --> InReview: Specialist starts investigation
    InReview --> Resolved: investigation completed, resolution recorded
    Open --> Resolved: The core reasons are known, resolution recorded
    Resolved --> Reopened: New result still requires investigation
    Reopened --> InReview: Investigation restarted
```

The automated reconciliation result and the manual investigation status are
separate concepts. Resolving a discrepancy does not modify the source records.
If late evidence changes the result to `MATCHED`, the discrepancy remains in
history but is no longer active. If the result remains discrepant and
invalidates a completed investigation, the discrepancy becomes `REOPENED`.


## 15. Risks

| ID | Risk | Likelihood | Impact | MVP response |
|---|---|---|---|---|
| RISK-001 | Real source systems may not share a reliable payment reference. | High | High | Treat the shared reference as an assumption; refine matching attributes before real integration. |
| RISK-002 | The chosen deadline may create false missing discrepancies. | Medium | High | Measure late-arrival scenarios and keep the deadline replaceable as a deployment setting. |
| RISK-005 | Users may not trust results they cannot explain. | Medium | High | Link results to source records, rules, transitions, and resolution history. |
| RISK-006 | Reprocessing may create duplicate outcomes. | Medium | High | Require idempotent processing and test replay scenarios. |
| RISK-010 | Sensitive information may be exposed in real data. | Medium | High | Define a security review before real data is allowed. |

## 16. Open Questions

| ID | Question |
|---|---|
| OQ-001 | Which identifiers and fallback attributes are actually available in real source systems? |
| OQ-002 | What reconciliation period and late-arrival deadline are acceptable to a real finance operations team? |
| OQ-003 | Which resolution categories and evidence are required by a real organization? |
| OQ-004 | What retention period is required by legal, regulatory, and organizational policy? |
| OQ-005 | How do real sources communicate corrections or reversals without modifying accepted history? |

## 17. Glossary

| Term | Definition |
|---|---|
| Payment | The real-world transfer of money represented by records in the source systems. |
| Payment record | One source system's representation of a payment. |
| Source record identifier | An identifier that uniquely identifies a record within one source system. |
| Common payment reference | A business reference present in both sources and used to identify equivalent records. |
| Counterpart or corresponding record | A record from the other source that represents the same payment. |
| Reconciliation | The process of comparing source records and determining their relationship. |
| Reconciliation period | The business time interval for which records are evaluated and statistics are grouped. |
| Reconciliation result | The platform's current automated conclusion after applying reconciliation rules. |
| Discrepancy | A non-matched reconciliation result that requires visibility or investigation. |
| Repeated delivery | Receipt of the same source record more than once; it is handled idempotently and is not a business duplicate. |
| Duplicate | Multiple distinct source records that unexpectedly represent the same payment in one source and period. |
| Late-arriving record | A source record received after the reconciliation deadline for its payment period. |
| Resolution | A specialist's recorded conclusion about a discrepancy; it does not alter source data. |
