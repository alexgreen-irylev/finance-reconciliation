# Non-Functional Requirements

## Financial Reconciliation Platform — MVP

These are minimum MVP quality requirements, not production banking service
levels. Numerical values without stakeholder evidence are design targets to
validate before a production pilot.

## 1. Reliability and Data Integrity

| ID | Requirement |
|---|---|
| NFR-REL-001 | Every received record ends in an observable accepted, rejected, or failed-pending-retry state. |
| NFR-REL-002 | Repeated delivery or processing does not create duplicate business data or change the correct outcome. |
| NFR-REL-003 | The same records, rules, period, and deadline state produce the same result. |
| NFR-REL-004 | Processing is not reported successful until enough state is persisted to continue or retry. |
| NFR-REL-005 | Replay preserves source identity uniqueness, one current result per payment group, and result history. |

## 2. Performance and Capacity

These are MVP design targets measured on a documented reference environment.

| ID | Requirement |
|---|---|
| NFR-PERF-001 | Sustain 100 source records per second for 10 minutes without record loss. |
| NFR-PERF-002 | Under target load, make 95% of results available within five seconds of acceptance when all required records are present. |
| NFR-PERF-003 | Convert 95% of eligible waiting groups to missing within five minutes after their deadline. |
| NFR-PERF-004 | With up to one million source records, complete 95% of list, detail, and statistics requests within two seconds, excluding external network latency. |

## 3. Security and Privacy

| ID | Requirement |
|---|---|
| NFR-SEC-001 | Require authentication for result and discrepancy interfaces. |
| NFR-SEC-002 | Permit only the financial operations role to view results or change investigation state. |
| NFR-SEC-003 | Use TLS for external HTTP communication outside local development. |
| NFR-SEC-004 | Do not store secrets in source control or application logs. |
| NFR-SEC-005 | Use synthetic data for development, demonstrations, and tests. Real financial or personal data requires a separate review. |
| NFR-SEC-006 | Exclude credentials and unnecessary sensitive attributes from logs; prefer stable internal correlation identifiers. |

## 4. Auditability

| ID | Requirement |
|---|---|
| NFR-AUD-001 | Do not overwrite accepted source values or audit entries. |
| NFR-AUD-002 | Trace every current result to source records, rule version, result transitions, and manual actions. |
| NFR-AUD-003 | Record audit times in UTC and identify the responsible service or user; calculate business periods in `Europe/Moscow`. |
| NFR-AUD-004 | Retain source records, results, discrepancies, and history for at least 90 days in the MVP environment. This is not a regulatory decision. |

## 5. Availability and Recoverability

| ID | Requirement |
|---|---|
| NFR-REC-001 | No production availability target applies. A restart must not require manual re-entry of accepted records. |
| NFR-REC-002 | After restart, persisted work resumes or remains safely retryable. |
| NFR-REC-003 | Document backup and restore before declaring the MVP complete. |
| NFR-REC-004 | Demonstrate consistent recovery of source records, current results, and audit history with an automated or documented restore test. |

## 6. Observability and Operability

| ID | Requirement |
|---|---|
| NFR-OBS-001 | Produce structured logs with timestamp, severity, component, operation, and correlation identifiers. |
| NFR-OBS-002 | Correlate processing by source record, payment-group or hashed common reference, and processing identifiers. |
| NFR-OBS-003 | Expose counts for intake outcomes, result types, failures, and retries; processing latency; reconciliation backlog; and consumer lag when messaging is used. |
| NFR-OBS-004 | Each running component exposes readiness and liveness information. |
| NFR-OBS-005 | Record a stable error category, affected subject, time, and retryability for failed processing. |

## 7. Maintainability and Evolvability

| ID | Requirement |
|---|---|
| NFR-MNT-001 | Isolate and test matching, amount, deadline, and duplicate rules independently of transport and UI code. |
| NFR-MNT-002 | Define versioned machine-readable contracts before implementing external API or event consumers. |
| NFR-MNT-003 | Manage persistent schema changes with versioned migrations. |
| NFR-MNT-004 | Run unit, integration, and contract checks without manual interaction. |
| NFR-MNT-005 | Give every independently deployed service a documented responsibility; do not require a service per entity or event topic. |

## 8. Usability

| ID | Requirement |
|---|---|
| NFR-USA-001 | Explain a result from one detail view: type, records, values, rule, deadline, and history. |
| NFR-USA-002 | Use terminology from [Terms and Definitions](../01-product.md/terms-and-definitions.md) in user-facing content. |
| NFR-USA-003 | Explain failed operations and retry options without exposing stack traces or credentials. |

## 9. Portability and Development Constraints

| ID | Requirement |
|---|---|
| NFR-PORT-001 | Run the complete MVP on a documented developer workstation, using containers where appropriate and without Kubernetes. |
| NFR-PORT-002 | Let a new developer start the platform from repository instructions and example configuration without real financial data. |

## 10. Verification

| Category | Primary method |
|---|---|
| Reliability | Idempotency, retry, replay, and restart integration tests |
| Performance | Repeatable workload test on the reference environment |
| Security | Configuration review, access tests, and secret scan |
| Auditability | Traceability and immutability tests |
| Recoverability | Backup and restore exercise |
| Observability | Log, metric, health, and failure-injection checks |
| Maintainability | Build checks, contract validation, and architecture review |
| Usability | Acceptance walkthrough using MVP use cases |
