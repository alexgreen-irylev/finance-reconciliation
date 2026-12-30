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

### Architecture Diagram (C4 Container View)

```mermaid
flowchart TB
    PPS["PPS<br/>[External System]<br/>Payment Provider"]
    OMS["OMS<br/>[External System]<br/>Order Management"]
    USER["Specialist / Operator<br/>[Person]"]

    subgraph FRP["Financial Reconciliation Platform"]
        UI["Web UI<br/>[FastAPI + Jinja2 + HTMX]"]
        GW["API Gateway<br/>[Nginx Reverse Proxy]"]
        KAFKA[("Apache Kafka<br/>[KRaft Broker / 7 Topics]")]

        INTAKE["Record Intake Service<br/>[Python / FastAPI / aiokafka]"]
        RECON["Reconciliation Service<br/>[Python / FastAPI / aiokafka]"]
        DISC["Discrepancy Service<br/>[Python / FastAPI / aiokafka]"]
        REPORT["Reporting Service<br/>[Python / FastAPI / aiokafka]"]
        AUDIT["Audit Service<br/>[Python / aiokafka]"]

        IDB[("intake_db<br/>[PostgreSQL]")]
        RDB[("reconciliation_db<br/>[PostgreSQL]")]
        DDB[("discrepancy_db<br/>[PostgreSQL]")]
        RPDB[("reporting_db<br/>[PostgreSQL]")]
        ADB[("audit_db<br/>[PostgreSQL]")]
    end

    USER -->|"HTTPS"| GW
    GW -->|"HTTP"| UI
    GW -->|"GET stats/lists/details"| REPORT
    GW -->|"POST investigations/resolutions"| DISC
    GW -->|"POST retries (Operator)"| RECON

    PPS -->|"source-payment-records"| KAFKA
    OMS -->|"source-payment-records"| KAFKA
    KAFKA -->|"record-intake-outcomes"| PPS
    KAFKA -->|"record-intake-outcomes"| OMS

    KAFKA <-->|"JSON events"| INTAKE
    KAFKA <-->|"JSON events"| RECON
    KAFKA <-->|"JSON events"| DISC
    KAFKA -->|"JSON events"| REPORT
    KAFKA -->|"all events"| AUDIT

    INTAKE ---|"SQL"| IDB
    RECON ---|"SQL"| RDB
    DISC ---|"SQL"| DDB
    REPORT ---|"SQL"| RPDB
    AUDIT ---|"SQL"| ADB
```

### End-to-End Sequence Diagram

```mermaid
sequenceDiagram
    actor Sources as PPS / OMS
    participant Kafka
    participant Intake
    participant Recon as Reconciliation
    participant Disc as Discrepancy
    participant Report as Reporting
    participant Audit
    actor User as Specialist / Operator
    participant GW as UI & Gateway

    Note over Sources,Kafka: 1. Source Record Intake
    Sources->>Kafka: source-payment-records
    Kafka->>Intake: consume record
    Intake->>Intake: validate & derive period<br/>tx(intake_db): inbox + outcome (+ accepted & outbox)
    Intake->>Kafka: record-intake-outcomes
    Intake->>Kafka: accepted-source-records (key: ref|period)
    Kafka-->>Sources: intake outcome

    Note over Kafka,Recon: 2. Reconciliation (+ scheduled deadline worker)
    Kafka->>Recon: accepted-source-records
    Recon->>Recon: tx(reconciliation_db): inbox + evaluate + history & outbox
    Recon->>Kafka: reconciliation-results (key: ref|period)

    Note over Kafka,Disc: 3. Discrepancy Handling
    Kafka->>Disc: reconciliation-results
    Disc->>Disc: tx(discrepancy_db): inbox + open/reopen/historical & outbox
    Disc->>Kafka: discrepancy-events (key: ref|period)

    Note over Kafka,Audit: 4. Read Model & Audit
    Kafka->>Report: all events -> tx(reporting_db): versioned upsert
    Kafka->>Audit: all events -> append-only insert (audit_db)

    Note over User,GW: 5. HTTPS Queries, Resolution & Retry
    User->>GW: view stats / list / detail
    GW->>Report: GET /api/v1/periods, /reconciliation-results
    Report-->>User: JSON response (via GW)

    User->>GW: investigate / resolve discrepancy
    GW->>Disc: POST /api/v1/discrepancies/{id}/...
    Disc->>Disc: tx: optimistic lock + update + outbox
    Disc->>Kafka: discrepancy-events
    Disc-->>User: updated status (via GW)

    opt Failed work (Operator)
        User->>GW: retry failed work
        GW->>Recon: POST /api/v1/reconciliation/retries/{id}
        Recon->>Recon: tx: lock failed_work + rerun + outbox
        Recon->>Kafka: processing-events
        Recon-->>User: retry result (via GW)
    end
```

## 2. Components

| Component | Responsibility |
|---|---|
| **Record Intake Service** | Consumes records from sources (for example PPS, OMS etc.); validates identifiers, amount, and timestamps; stores receipt outcomes; enforces uniqueness by `(source system, source record identifier)`; preserves accepted values; publishes accepted records and intake outcomes. Identical redelivery succeeds without new business data; conflicting values for an accepted identity are rejected. |
| **Reconciliation Service** | Builds payment groups from accepted records, applies reconciliation rules, stores the current result and append-only history, evaluates expired `WAITING` groups, and recalculates groups after late arrivals. |
| **Discrepancy Service** | Opens and maintains investigations for discrepant results; supports `OPEN`, `IN_REVIEW`, `RESOLVED`, and `REOPENED`; records resolution category, comment, actor, and time; makes a discrepancy historical after a later match. |
| **Reporting Service** | Builds an eventually consistent read model for result details, history, statistics, and filters by period, result, investigation status, source, and payment reference. Repeated deliveries and historical results remain visible but do not change current counts. |
| **Audit Service** | Stores append-only receipt, processing, result, retry, and investigation events. Event IDs prevent duplicate audit entries. |
| **API Gateway and Web UI** | Authenticate specialists and route result queries, investigation actions, and authorized retry commands. Business rules remain in the owning services. |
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

A payment group contains records with the same common payment reference and calendar day. Its deadline is 24 hours after that day ends. The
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
compatible so services can be deployed independently.

Input records are keyed by `(source system, source record identifier)`.
Accepted-record and result events are keyed by `(common payment reference,
reconciliation period)`. This preserves ordering for one record or payment
group while different groups are processed in parallel.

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
dead-letter topic with their reason and can be retried by an authorized user.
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
