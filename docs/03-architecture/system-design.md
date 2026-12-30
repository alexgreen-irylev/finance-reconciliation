# System Design

## 1. Architecture

The Financial Reconciliation Platform uses independently deployable
microservices and Kafka for payment-record processing. Each service owns its
database; services exchange versioned events and never access another service's
data directly. The Web UI uses authenticated HTTPS APIs.

This structure separates responsibilities that change and scale differently:

- **Record Intake** validates one external record, enforces source identity,
  and preserves accepted values.
- **Reconciliation** evaluates groups of trusted records, handles deadlines and
  late arrivals, and applies financial rules.
- **Discrepancy, Reporting, and Audit** react to results without delaying the
  main processing flow.

Kafka decouples these services, supports replay after failure, and allows them
to scale independently. The trade-off is eventual consistency and additional
delivery handling, addressed through idempotent consumers and inbox/outbox
processing.

The overall acrhitecture diagram:

```mermaid
flowchart LR
    PPS[Payment Provider System] --> K[(Kafka)]
    OMS[Order Management System] --> K

    K --> INTAKE[Record Intake Service]
    INTAKE --> K
    K --> RECON[Reconciliation Service]
    RECON --> K
    K --> DISC[Discrepancy Service]
    DISC --> K
    K --> REPORT[Reporting Service]
    K --> AUDIT[Audit Service]

    USER[Financial operations specialist / operator] -->|HTTPS| UI[Web UI]
    UI --> API[API Gateway]
    API --> REPORT
    API --> DISC
    API -->|Retry commands| RECON

    INTAKE --- IDB[(Intake DB)]
    RECON --- RDB[(Reconciliation DB)]
    DISC --- DDB[(Discrepancy DB)]
    REPORT --- RPDB[(Reporting DB)]
    AUDIT --- ADB[(Audit DB)]
```

## 2. Components

| Component | Responsibility |
|---|---|
| **Record Intake Service** | Consumes records from sources (for example PPS, OMS etc.); validates identifiers, amount, and timestamps; derives `reconciliation_period` (`Europe/Moscow` date of `occurrence_time`); stores receipt outcomes; enforces uniqueness by `(source system, source record identifier)`; preserves accepted values; publishes accepted records and intake outcomes. Identical redelivery succeeds without new business data; conflicting values for an accepted identity are rejected. |
| **Reconciliation Service** | Builds payment groups from accepted records, applies reconciliation rules, stores the current result (with a monotonic `result_version`) and append-only history, evaluates expired `WAITING` groups, recalculates groups after late arrivals, and owns dead-letter tracking and authorized manual retry execution for failed reconciliation work. |
| **Discrepancy Service** | Opens and maintains investigations for discrepant results; supports `OPEN`, `IN_REVIEW`, `RESOLVED`, and `REOPENED`; records resolution category, comment, actor, and time; enforces optimistic concurrency control (`version` / `result_version`) against late-arriving records; makes a discrepancy historical after a later `MATCHED` result. |
| **Reporting Service** | Builds an eventually consistent, out-of-order-resilient read model for result details, history, statistics, failed-work visibility, and filters by period, result, investigation status, source, and payment reference. Repeated deliveries and historical results remain visible but do not change current counts. |
| **Audit Service** | Stores append-only receipt, processing, result, retry, and investigation events. Event IDs prevent duplicate audit entries; chronological order is reconstructed from `event_time` rather than topic arrival order. |
| **API Gateway and Web UI** | Authenticate specialists and operators and route result queries (`Reporting`), investigation actions (`Discrepancy`), and authorized retry commands (`Reconciliation`). Business rules remain in the owning services. |
| **Kafka** | Carries source records and business events durably. Partitioning provides parallel processing while preserving order for the same business key. |

The Intake and Reconciliation services are separate because they protect
different invariants (fulfill different purposes).

Intake reasons about a source-record identity and must
filter invalid or repeated input.

Reconciliation reasons about a payment-group
identity and may run when a record arrives, a deadline passes, or failed work
is retried.

Therefore, reconciliation receives only valid, immutable records
and can operate independently of source-system behavior.

## 3. Reconciliation Logic

A payment group contains records with the same common payment reference and
`Europe/Moscow` calendar day. Its deadline is 24 hours after that day ends. The
Reconciliation Service evaluates the group in this order:

1. Multiple distinct records from either source produce `DUPLICATE`.
2. One PPS and one OMS record produce `MATCHED` when amounts are equal, or
   `AMOUNT_MISMATCH` when they differ.
3. One source only produces `WAITING` before the deadline and `MISSING` after
   it.

An internal scheduled worker evaluates persisted waiting groups after their
deadline without requiring a new message. Every result records its evidence,
rule version, evaluation time, deadline, and explanation. When new evidence
changes a result, the previous result remains in history.

## 4. Communication

### Kafka topics

| Topic | Producer | Consumers | Purpose |
|---|---|---|---|
| `source-payment-records` | PPS, OMS | Intake | Original records submitted for processing. |
| `record-intake-outcomes` | Intake | PPS, OMS, Reporting, Audit | Acceptance, rejection, redelivery, conflict, or failure. |
| `accepted-source-records` | Intake | Reconciliation, Reporting, Audit | Valid immutable records. |
| `reconciliation-results` | Reconciliation | Discrepancy, Reporting, Audit | Current result changes and supporting evidence. |
| `discrepancy-events` | Discrepancy | Reporting, Audit | Investigation and resolution changes. |
| `processing-events` | Processing services | Reporting, Audit | Failures, retries, and recoveries. |

Every event contains a schema version, unique event ID, timezone-aware event
time, correlation ID, producer, and business key. Schemas remain backward
compatible so services can be deployed independently. `reconciliation-results`
events also carry a monotonic `result_version` and a summary snapshot of
supporting source records so downstream consumers (`Discrepancy`, `Reporting`)
can handle out-of-order cross-topic arrival and detect stale updates safely.

Input records are keyed by `(source system, source record identifier)`.
Accepted-record and result events are keyed by `(common payment reference,
reconciliation period)`. This preserves ordering for one record or payment
group within a topic while different groups are processed in parallel. Because
Kafka does not guarantee ordering across *different* topics, `Reporting` uses
order-independent upserts guarded by version numbers (see
[ADR-002](decisions/ADR-002-reporting-out-of-order-resilience.md)).

### Processing flow

1. PPS or OMS publishes a source record.
2. Intake stores its outcome and publishes an accepted record when valid.
3. Reconciliation stores and publishes the current group result.
4. Discrepancy updates the investigation when the result requires it.
5. Reporting updates specialist views and statistics.
6. Audit records every processing and decision event.

PPS and OMS consume intake outcomes using the source identity and correlation
ID. Specialist queries and commands use HTTPS; the event-processing flow does
not use synchronous service-to-service calls.

## 5. Reliability, Security, and Operations

Kafka delivers at least once. A consumer acknowledges a message only after its
database transaction commits. That transaction stores the event ID in an
inbox, applies the business change, and writes outgoing events to an outbox.
The outbox publisher sends them to Kafka. Unique constraints and event IDs make
redelivery safe.

Transient failures are retried with backoff. Repeated failures move to a
dead-letter topic with their reason, persist a retryable failed-work record in
the owning processing service, and emit a `processing-events` notification so
operators can view and trigger an authorized retry through the API Gateway
without concurrent duplicate execution (see
[ADR-001](decisions/ADR-001-retry-and-dlq-ownership.md)).
Kafka offsets, inbox/outbox state, and persisted deadlines allow work to resume
after restart without re-entering accepted records.

- Kafka and HTTPS use encrypted transport; Kafka permissions limit topic
  access.
- Specialist endpoints require authentication and authorize investigation and
  retry actions.
- Credentials and unnecessary sensitive data are excluded from events and
  logs; correlation IDs connect processing steps.
- Every service exposes liveness, readiness, structured logs, and metrics.
- Metrics cover intake outcomes, result types, failures, retries, latency,
  deadline backlog, dead-letter count, and Kafka consumer lag.
- Kafka partitions, consumer instances, and database indexes support the
  capacity and response-time targets defined in the NFRs.

## 6. Architecture Decision Records (ADRs)

Detailed rationale, trade-offs, and alternatives for key design decisions and
MVP-study simplifications are recorded in `docs/03-architecture/decisions/`:

- [ADR-001: Retry Routing and Dead-Letter Recovery Ownership](decisions/ADR-001-retry-and-dlq-ownership.md)
- [ADR-002: Out-of-Order Cross-Topic Resilience in Reporting](decisions/ADR-002-reporting-out-of-order-resilience.md)
- [ADR-003: Concurrency Control Between Specialist Resolutions and Late Records](decisions/ADR-003-discrepancy-concurrency-control.md)
- [ADR-004: Strict Calendar-Day Partitioning and Midnight Boundary Trade-off](decisions/ADR-004-midnight-boundary-tradeoff.md)
- [ADR-005: MVP Local Deployment Topology and Shared Infrastructure Library](decisions/ADR-005-mvp-local-topology-and-shared-library.md) *(Educational MVP scope only — does not refer to a production system)*
- [ADR-006: MVP Technology Stack](decisions/ADR-006-technology-stack.md)
