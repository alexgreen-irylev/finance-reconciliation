# Domain Description
## Financial Reconciliation Platform — MVP

| Field | Value |
|---|---|
| Status | Baselined for MVP analysis |
| Version | 1.1 |
| Last updated | 2026-07-28 |

## 1. Domain Purpose

The domain is responsible for determining whether independent source records
describe the expected payment consistently and for managing the investigation
of exceptions.

The platform does not execute payments, own orders, or correct source systems.
It observes records produced elsewhere and stores its conclusions and evidence.

## 2. Domain Boundaries

The MVP contains four logical domain areas:

| Area | Responsibility |
|---|---|
| Record intake | Accept, validate, identify, and preserve source payment records. |
| Reconciliation | Group corresponding records and apply deterministic classification rules. |
| Discrepancy management | Track investigation and resolution of non-matched outcomes. |
| Reconciliation reporting | Present current results, history, and aggregated statistics. |

These are responsibility boundaries, not a decision to create four deployable
microservices. Deployment boundaries belong to architecture design.

The following capabilities remain outside the domain boundary:

- payment execution and authorization;
- order lifecycle management;
- source-system correction;
- refunds, chargebacks, commissions, and settlements;
- configurable or probabilistic matching;
- regulatory reporting.

## 3. Core Concepts

### 3.1 Payment

A real-world transfer of money. The platform does not store a payment as an
independently authoritative object; it infers a payment group from source
records.

### 3.2 Source Payment Record

An immutable observation of a payment received from PPS or OMS.

**Identity**

`SourceSystem + SourceRecordId`

**Important attributes**

- source system;
- source record ID;
- common payment reference;
- amount;
- occurred-at timestamp;
- source-produced timestamp;
- platform-received timestamp.

### 3.3 Payment Group

The aggregate of accepted source records that the MVP considers evidence about
the same payment.

**Business key**

`CommonPaymentReference + ReconciliationPeriod`

The platform may assign an internal `PaymentGroupId` so that other concepts do
not depend directly on a mutable matching strategy.

### 3.4 Reconciliation Result

The current automated conclusion for a payment group.

Possible types:

- `WAITING`
- `MATCHED`
- `MISSING`
- `AMOUNT_MISMATCH`
- `DUPLICATE`

A result records the rule version, evaluation time, deadline, supporting record
IDs, and explanation data. Previous results are retained as history.

### 3.5 Discrepancy

An investigation case associated with a current or historical non-matched
result. It has a manual lifecycle independent of the automated result type.

Investigation statuses for an active discrepancy:

- `OPEN`
- `IN_REVIEW`
- `RESOLVED`
- `REOPENED`

### 3.6 Resolution

The specialist's conclusion about a discrepancy. It contains a category,
comment, actor, and timestamp. It does not change source records or falsify the
automated result.

Example MVP resolution categories:

- `SOURCE_DELAY_CONFIRMED`
- `SOURCE_DATA_ERROR`
- `DUPLICATE_CONFIRMED`
- `EXPECTED_DIFFERENCE`
- `OTHER`

These categories are initial product choices and should be validated with real
operations users before a production pilot.

## 4. Value Objects

| Value object | Meaning and constraints |
|---|---|
| SourceSystem | Enumeration containing `PPS` and `OMS`. |
| SourceRecordIdentity | Source system plus non-empty source record ID. |
| CommonPaymentReference | Non-empty reference used by the fixed MVP equivalence rule. |
| Money | Positive decimal value with two-decimal precision and currency `RUB`. |
| ReconciliationPeriod | Calendar day calculated in `Europe/Moscow`. |
| ReconciliationDeadline | Instant 24 hours after the end of the reconciliation period. |
| ResultType | One of the five automated result types. |
| InvestigationStatus | One of the four manual investigation states. |
| RuleVersion | Identifier of the rule set that produced a result. |

## 5. Domain Model

```mermaid
classDiagram
    class SourcePaymentRecord {
        +SourceRecordIdentity identity
        +CommonPaymentReference paymentReference
        +Money amount
        +Instant occurredAt
        +Instant producedAt
        +Instant receivedAt
    }

    class PaymentGroup {
        +PaymentGroupId id
        +CommonPaymentReference paymentReference
        +ReconciliationPeriod period
        +ReconciliationDeadline deadline
        +addRecord()
        +reconcile()
    }

    class ReconciliationResult {
        +ResultId id
        +ResultType type
        +RuleVersion ruleVersion
        +Instant evaluatedAt
        +String explanation
    }

    class Discrepancy {
        +DiscrepancyId id
        +InvestigationStatus status
        +startInvestigation()
        +resolve()
        +reopen()
    }

    class Resolution {
        +ResolutionCategory category
        +String comment
        +ActorId actor
        +Instant resolvedAt
    }

    PaymentGroup "1" o-- "1..*" SourcePaymentRecord : groups
    PaymentGroup "1" *-- "1..*" ReconciliationResult : result history
    PaymentGroup "1" --> "0..1" ReconciliationResult : current result
    PaymentGroup "1" --> "0..1" Discrepancy : investigation case
    Discrepancy "1" o-- "0..*" Resolution : resolution history
```

The diagram is conceptual. It does not prescribe database tables, foreign keys,
or service boundaries.

## 6. Aggregate Boundaries and Invariants

### 6.1 Payment Group Aggregate

The Payment Group protects automated reconciliation consistency.

**Invariants**

1. A source-record identity can be accepted only once.
2. All records in a group share the same common payment reference and period.
3. There is exactly one current reconciliation result per group.
4. A new current result does not delete earlier results.
5. `MATCHED` requires exactly one PPS and one OMS record with equal amounts.
6. `AMOUNT_MISMATCH` requires equivalent records from both sources with
   different amounts.
7. `MISSING` cannot be produced before the deadline.
8. `DUPLICATE` requires multiple distinct record identities from at least one
   source.

Whether global record uniqueness is enforced by this aggregate or by record
intake storage is an architecture concern. The domain invariant remains the
same.

### 6.2 Discrepancy Aggregate

The Discrepancy protects the investigation lifecycle.

**Invariants**

1. A discrepancy exists only for a non-matched result.
2. Resolving requires a resolution category, comment, actor, and timestamp.
3. Resolution cannot change source evidence or the automated result.
4. A resolved discrepancy is reopened when new evidence changes the current
   automated result to a discrepant outcome that requires investigation.
5. Every investigation transition is retained in history.
6. If the current result becomes `MATCHED`, the discrepancy remains historical
   evidence but is excluded from active discrepancy views and counts.

The Payment Group and Discrepancy may be separate consistency boundaries. A
result-change notification can cause discrepancy creation or reopening. This
allows architecture design to consider eventual consistency without embedding
it prematurely in the domain definition.

## 7. Domain Services and Policies

### Reconciliation Policy

Applies the fixed MVP rule set to the records and deadline state of one payment
group. It returns a result decision and explanation; it does not perform
transport or persistence.

Evaluation precedence for the MVP:

1. If either source has multiple distinct records, return `DUPLICATE`.
2. If both sources have exactly one record:
   - return `MATCHED` when amounts are equal;
   - otherwise return `AMOUNT_MISMATCH`.
3. If only one source is present:
   - return `WAITING` before the deadline;
   - return `MISSING` at or after the deadline.

This precedence ensures that a group with duplicates is not incorrectly shown
as a simple match or amount mismatch.

### Reconciliation Period Policy

Calculates the `Europe/Moscow` calendar day and its deadline from a payment's
occurrence time.

### Discrepancy Lifecycle Policy

Determines whether a non-matched result opens a discrepancy, keeps an existing
case active, or reopens a resolved case after new discrepant evidence. When a
group becomes `MATCHED`, any earlier discrepancy remains historical evidence
but is no longer active.

## 8. State Models

### 8.1 Automated Result

```mermaid
stateDiagram-v2
    [*] --> Waiting: First valid record
    Waiting --> Matched: Equal counterpart arrives
    Waiting --> AmountMismatch: Unequal counterpart arrives
    Waiting --> Duplicate: Additional same-source record arrives
    Waiting --> Missing: Deadline passes
    Missing --> Matched: Equal late counterpart arrives
    Missing --> AmountMismatch: Unequal late counterpart arrives
    Missing --> Duplicate: Additional record creates duplicate
    Matched --> Duplicate: Additional same-source record arrives
    AmountMismatch --> Duplicate: Additional same-source record arrives
```

The model omits source corrections because the MVP treats accepted source
records as immutable.

### 8.2 Investigation

```mermaid
stateDiagram-v2
    [*] --> Open: Discrepancy created
    Open --> InReview: Investigation started
    Open --> Resolved: Resolution recorded
    InReview --> Resolved: Resolution recorded
    Resolved --> Reopened: New result still requires investigation
    Reopened --> InReview: Investigation restarted
    Reopened --> Resolved: Resolution recorded
```

## 9. Domain Events

These are semantic domain events, not yet Kafka contract or topic names.

| Event | Meaning |
|---|---|
| SourcePaymentRecordAccepted | A valid new source observation became available for reconciliation. |
| SourcePaymentRecordRejected | Received input failed validation or conflicted with an accepted identity. |
| SourcePaymentRecordRedelivered | An already accepted identical record was received again without business side effects. |
| ReconciliationResultChanged | A payment group's current automated conclusion changed. |
| ReconciliationDeadlineReached | A waiting group became eligible for missing evaluation. |
| DiscrepancyOpened | A non-matched result requires investigation. |
| DiscrepancyInvestigationStarted | A specialist took responsibility for investigation. |
| DiscrepancyResolved | A specialist recorded a resolution. |
| DiscrepancyReopened | New automated evidence invalidated the completed investigation state. |

Event schemas, delivery guarantees, partition keys, and Kafka topic design are
architecture and contract decisions.

## 10. Key Domain Decisions Still Subject to Validation

- availability and uniqueness of the common payment reference;
- daily period and 24-hour deadline;
- exact duplicate definition and precedence;
- resolution categories;
- correction and reversal semantics;
- whether production workflows need an explicit terminal status for a
  discrepancy that becomes historical after a late match.

The MVP choices are sufficient for implementation, but they must not be assumed
to represent every financial organization.
