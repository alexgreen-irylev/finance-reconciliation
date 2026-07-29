# Domain Description

## Financial Reconciliation Platform — MVP

Terminology is defined in
[Terms and Definitions](../01-product.md/terms-and-definitions.md).

## 1. Purpose and Boundary

The domain compares independent payment records and manages exceptions. It does
not execute payments, own orders, or correct source systems.

| Area | Responsibility |
|---|---|
| Record intake | Accept, validate, identify, and preserve source records. |
| Reconciliation | Group records and apply deterministic rules. |
| Discrepancy management | Track investigation and resolution. |
| Reporting | Present results, history, and statistics. |

These are logical responsibilities, not deployable-service boundaries.
Refunds, chargebacks, commissions, settlements, source corrections,
probabilistic matching, and regulatory reporting are outside MVP scope.

## 2. Core Model

| Concept | Definition and key data |
|---|---|
| Source Payment Record | Immutable PPS or OMS observation. Identity: `SourceSystem + SourceRecordId`. Contains common reference, amount, occurrence, production, and receipt times. |
| Payment Group | Records with the same `CommonPaymentReference + ReconciliationPeriod`. May have an internal stable ID. |
| Reconciliation Result | Current automated conclusion: `WAITING`, `MATCHED`, `MISSING`, `AMOUNT_MISMATCH`, or `DUPLICATE`. Stores rule version, evaluation time, deadline, supporting records, and explanation; prior results remain in history. |
| Discrepancy | Investigation case for a current or historical non-matched result. Status: `OPEN`, `IN_REVIEW`, `RESOLVED`, or `REOPENED`. |
| Resolution | Category, comment, actor, and time recorded by a specialist. It does not alter evidence or the automated result. |

Initial resolution categories are `SOURCE_DELAY_CONFIRMED`,
`SOURCE_DATA_ERROR`, `DUPLICATE_CONFIRMED`, `EXPECTED_DIFFERENCE`, and `OTHER`.
They require validation with operations users.

## 3. Value Objects

| Value object | Constraint |
|---|---|
| SourceSystem | `PPS` or `OMS` |
| SourceRecordIdentity | Source plus non-empty source record ID |
| CommonPaymentReference | Non-empty reference used by the MVP equivalence rule |
| Money | Positive RUB amount with two-decimal precision |
| ReconciliationPeriod | Calendar day in `Europe/Moscow` |
| ReconciliationDeadline | 24 hours after the period ends |
| ResultType | One of the five automated result types |
| InvestigationStatus | One of the four manual statuses |
| RuleVersion | Identifier of the applied rule set |

## 4. Aggregates and Invariants

### Payment Group

1. A source-record identity is accepted once.
2. All records share a common payment reference and period.
3. Each group has exactly one current result; replacing it retains history.
4. `MATCHED` requires exactly one PPS and one OMS record with equal amounts.
5. `AMOUNT_MISMATCH` requires one equivalent record from each source with
   unequal amounts.
6. `MISSING` cannot occur before the deadline.
7. `DUPLICATE` requires multiple distinct identities from at least one source.

Global identity enforcement is an architecture concern; the invariant is not.

### Discrepancy

1. A discrepancy represents a non-matched result.
2. Resolution requires category, comment, actor, and timestamp.
3. Resolution cannot alter source evidence or an automated result.
4. New discrepant evidence reopens a resolved case when investigation is
   required.
5. Every status transition remains in history.
6. A later match makes the discrepancy historical and excludes it from active
   views and counts.

Payment Group and Discrepancy may be separate consistency boundaries connected
by result-change notifications.

## 5. Policies

### Reconciliation

Evaluate a payment group in this order:

1. Multiple distinct records in either source → `DUPLICATE`.
2. One record from each source → `MATCHED` when amounts are equal; otherwise
   `AMOUNT_MISMATCH`.
3. One source only → `WAITING` before the deadline; otherwise `MISSING`.

### Period

Derive the `Europe/Moscow` calendar day and deadline from payment occurrence
time.

### Discrepancy Lifecycle

A non-matched result opens or maintains a discrepancy. New discrepant evidence
may reopen a resolved case. A match makes the earlier case historical.

## 6. State Transitions

| Model | Allowed transitions |
|---|---|
| Automated result | New → `WAITING`; `WAITING` → `MATCHED`, `AMOUNT_MISMATCH`, `DUPLICATE`, or `MISSING`; `MISSING` → `MATCHED`, `AMOUNT_MISMATCH`, or `DUPLICATE`; `MATCHED` or `AMOUNT_MISMATCH` → `DUPLICATE`. |
| Investigation | New → `OPEN`; `OPEN` → `IN_REVIEW` or `RESOLVED`; `IN_REVIEW` → `RESOLVED`; `RESOLVED` → `REOPENED`; `REOPENED` → `IN_REVIEW` or `RESOLVED`. |

Source-correction transitions are excluded because accepted MVP records are
immutable.

## 7. Domain Events

These are semantic events, not transport contracts or topic names.

| Event | Meaning |
|---|---|
| SourcePaymentRecordAccepted | A valid new record is available. |
| SourcePaymentRecordRejected | Input failed validation or conflicted with an identity. |
| SourcePaymentRecordRedelivered | Identical accepted input arrived again without side effects. |
| ReconciliationResultChanged | A payment group's current result changed. |
| ReconciliationDeadlineReached | A waiting group became eligible for missing evaluation. |
| DiscrepancyOpened | A result requires investigation. |
| DiscrepancyInvestigationStarted | A specialist started investigation. |
| DiscrepancyResolved | A specialist recorded a resolution. |
| DiscrepancyReopened | New evidence invalidated completed investigation state. |

Schemas, delivery guarantees, partitioning, and topics are architecture
decisions.

## 8. Decisions to Validate

- common payment reference availability and uniqueness;
- daily period and 24-hour deadline;
- duplicate definition and precedence;
- resolution categories;
- correction and reversal semantics;
- whether a late match needs an explicit terminal discrepancy status.
