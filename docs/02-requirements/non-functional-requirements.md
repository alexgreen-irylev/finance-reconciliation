# Non-Functional Requirements
## Financial Reconciliation Platform — MVP

| Field | Value |
|---|---|
| Status | Baselined for MVP |
| Version | 1.0 |
| Last updated | 2026-07-27 |

## 1. Purpose

These requirements define the minimum quality attributes that can influence the
MVP design or demonstrate its reliability. They are not production banking
service levels.

Values that have no real stakeholder evidence are marked as **MVP design
targets** and should be revisited before a production pilot.

## 2. Reliability and Data Integrity

### NFR-REL-001: No silent loss

Every received record shall end in one observable state: accepted, rejected, or
failed pending retry.

### NFR-REL-002: Idempotent processing

Repeated delivery or processing of the same source-record identity shall not
change the correct business outcome or create duplicate business data.

### NFR-REL-003: Deterministic reconciliation

Given the same accepted source records, rules, period definition, and deadline
state, reconciliation shall produce the same current result.

### NFR-REL-004: Atomic business outcome

A source record shall not be reported as successfully processed unless the
state needed to continue or retry reconciliation has been persisted.

### NFR-REL-005: Replay safety

Replaying accepted input after a failure shall preserve source-record
uniqueness, one current result per payment group, and complete result history.

## 3. Performance and Capacity

The following are MVP design targets, not measured business SLAs.

### NFR-PERF-001: Ingestion throughput

The system shall sustain at least 100 source records per second for 10 minutes
on the documented reference development environment without record loss.

### NFR-PERF-002: Reconciliation latency

For at least 95% of records when the system is within the target load, the
current result shall be available within five seconds after acceptance when all
required records are present.

### NFR-PERF-003: Deadline evaluation

At least 95% of eligible waiting groups shall become missing results within
five minutes after their deadline.

### NFR-PERF-004: Query responsiveness

For a data set of up to one million source records, 95% of result-list,
result-detail, and statistics requests shall complete within two seconds on the
reference environment, excluding network latency outside the platform.

## 4. Security and Privacy

### NFR-SEC-001: Authentication

Result and discrepancy interfaces shall require an authenticated identity.

### NFR-SEC-002: Authorization boundary

Only the financial operations role shall be permitted to view financial
results or change investigation state in the MVP.

### NFR-SEC-003: Transport protection

External HTTP communication shall use TLS outside a local-only development
environment.

### NFR-SEC-004: Secret handling

Passwords, tokens, private keys, and connection credentials shall not be stored
in source control or written to application logs.

### NFR-SEC-005: Synthetic data

MVP development, demonstrations, and automated tests shall use synthetic data.
Introducing real personal or financial data requires a separate security and
privacy review.

### NFR-SEC-006: Log minimization

Application logs shall not contain complete credentials or unnecessary
sensitive payment attributes. Stable internal identifiers shall be preferred
for correlation.

## 5. Auditability

### NFR-AUD-001: Immutable source evidence

Accepted source values and existing audit entries shall not be overwritten by
reconciliation or manual resolution.

### NFR-AUD-002: Traceability

Every current result shall be traceable to its source records, applied rule
version, result transitions, and relevant manual actions.

### NFR-AUD-003: Time and identity

Audit entries shall use UTC timestamps and identify the responsible service or
authenticated user. Business period calculations shall use
`Europe/Moscow`.

### NFR-AUD-004: MVP retention

Source records, results, discrepancies, and audit history shall be retained for
at least 90 days in the MVP environment. This is a design assumption, not a
regulatory retention decision.

## 6. Availability and Recoverability

### NFR-REC-001: MVP availability

No production availability percentage is committed for the MVP. A component
restart shall not require accepted source records to be entered manually
again.

### NFR-REC-002: Restart recovery

After an unplanned process restart, persisted accepted work shall resume or be
eligible for retry without producing duplicate business outcomes.

### NFR-REC-003: Backup and restore

The repository shall contain a documented procedure for backing up and
restoring persistent MVP data before the MVP is declared complete.

### NFR-REC-004: Restore verification

At least one automated or documented restore test shall demonstrate that
source records, current results, and audit history can be recovered
consistently.

## 7. Observability and Operability

### NFR-OBS-001: Structured logging

Application components shall produce structured logs with timestamp, severity,
component, operation, and correlation identifiers.

### NFR-OBS-002: Correlation

Processing shall be traceable using source-record, common-payment-reference
hash or internal payment-group, and processing correlation identifiers.

### NFR-OBS-003: Metrics

The system shall expose at least:

- received, accepted, rejected, and repeatedly delivered record counts;
- reconciliation results by type;
- processing failures and retry counts;
- processing latency;
- reconciliation backlog;
- event-consumer lag if asynchronous messaging is used.

### NFR-OBS-004: Health

Each independently running component shall expose readiness and liveness
information suitable for local operation and automated testing.

### NFR-OBS-005: Actionable failures

Failed processing shall record a stable error category, affected subject
identifier, time, and whether retry is appropriate.

## 8. Maintainability and Evolvability

### NFR-MNT-001: Rule isolation

Matching, amount comparison, deadline, and duplicate rules shall be isolated
from transport and user-interface code and covered by automated tests.

### NFR-MNT-002: Contract definition

External APIs and asynchronous event payloads shall have versioned,
machine-readable contracts before implementation of their consumers.

### NFR-MNT-003: Database evolution

Persistent schema changes shall be managed by versioned migrations committed
to source control.

### NFR-MNT-004: Automated quality checks

The build shall run unit tests, integration tests, and contract validation
without requiring manual interaction.

### NFR-MNT-005: Architecture restraint

Every independently deployed service shall have a documented responsibility
and ownership boundary. The MVP shall not require one service per domain
entity or per Kafka topic.

## 9. Usability

### NFR-USA-001: Explainable result

A specialist shall be able to identify the result type, compared records,
relevant values, applied rule, deadline, and history from one result-detail
view.

### NFR-USA-002: Visible terminology

User-facing statuses and terms shall match the BRD glossary.

### NFR-USA-003: Error clarity

User-facing failures shall explain what operation failed and whether the user
can retry, without exposing stack traces or internal credentials.

## 10. Portability and Development Constraints

### NFR-PORT-001: Local execution

The complete MVP shall run on a documented developer workstation using
container-based dependencies where appropriate, without Kubernetes.

### NFR-PORT-002: Reproducible setup

A new developer shall be able to start the platform from repository
instructions and example configuration without obtaining real financial data.

## 11. Verification Summary

| Category | Primary verification |
|---|---|
| Reliability | Idempotency, retry, replay, and restart integration tests |
| Performance | Repeatable workload test on a documented reference environment |
| Security | Configuration review, access tests, secret scan |
| Auditability | Traceability and immutability tests |
| Recoverability | Backup/restore exercise |
| Observability | Log, metric, health, and failure-injection checks |
| Maintainability | Build checks, contract validation, architecture review |
| Usability | Acceptance walkthrough using MVP use cases |
