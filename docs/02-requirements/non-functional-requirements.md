# Non-Functional Requirements

These are minimum quality requirements. They don't represent production service
levels. They are just arbitrary design targets.

## 1. Reliability and Data Integrity (надежность и целостность данных)

| ID | Requirement |
|---|---|
| NFR-REL-001 | Every received record ends in an observable state (accepted, rejected, failed, etc.). No received record shall be silently discarded. |
| NFR-REL-002 | Idempotent and safe data processing: handling the same delivery more than once must not create additional records and replying events must not corrupt data or produce unintended duplicates. |

## 2. Performance and Capacity (производительность и пропускная способность)

| ID | Requirement |
|---|---|
| NFR-PERF-001 | Sustain 100 source records per second for 10 minutes without record loss. |
| NFR-PERF-002 | Under target load, make 95% of reconciliation results available within five seconds after the final required source record is for the reconciliation group is accepted. |
| NFR-PERF-003 | Convert 95% of eligible waiting groups to "missing" state within five minutes after their deadline. |
| NFR-PERF-004 | With up to one million source records, complete 95% of reconciliation list, result detail, and statistics requests within two seconds, excluding external network latency (p95 server-side request latency ≤ 2 seconds). |

## 3. Security and Privacy (безопасность и конфиденциальность)

| ID | Requirement |
|---|---|
| NFR-SEC-001 | Require authentication for result and discrepancy interfaces. |
| NFR-SEC-002 | Exclude credentials and unnecessary sensitive attributes from logs; prefer stable internal correlation identifiers. |

## 4. Auditability (аудируемость)

| ID | Requirement |
|---|---|
| NFR-AUD-001 | Do not overwrite accepted source values or audit entries. |
| NFR-AUD-002 | Record audit times with timezone values |
| NFR-AUD-003 | Identify the responsible service or user for a record |

## 5. Availability and Recoverability (доступность и восстанавливаемость после сбоев)

| ID | Requirement |
|---|---|
| NFR-REC-001 | No production availability target applies. A restart must not require manual re-entry of accepted records. |
| NFR-REC-002 | After restart, persisted work resumes or remains safely retryable. |

## 6. Observability and Operability (наблюдаемость и эксплуатационная пригодность)

| ID | Requirement |
|---|---|
| NFR-OBS-001 | Operational metrics exposure: counts for intake outcomes, result types, failures, and retries; processing latency; reconciliation backlog; and consumer lag when messaging is used. |
| NFR-OBS-002 | Each running component exposes readiness and liveness information. |

## 7. Maintainability and Evolvability (поддерживаемость и способность к развитию)

| ID | Requirement |
|---|---|
| NFR-MNT-001 | Keep service boundaries, event schemas, and API contracts versioned and documented so changes can be made independently without breaking consumers. |

## 8. Usability

| ID | Requirement |
|---|---|
| NFR-USA-001 | Allow a specialist to locate a payment group, see its reconciliation explanation, and resolve a discrepancy using clear status labels and validation messages. |

## 9. Portability and Development Constraints (переносимость и ограничения разработки)

| ID | Requirement |
|---|---|
| NFR-PORT-001 | Let a new developer start the platform from repository instructions and example configuration. |

## 10. Verification

| Category | Primary method |
|---|---|
| Reliability | Idempotency, retry, replay, and restart integration tests |
| Performance | Repeatable workload test on the reference environment |
| Security | Configuration review, and secret scan |
| Auditability | Traceability and immutability tests |
| Recoverability | Backup and restore exercise |
| Observability | Log, metric, health, and failure-injection checks |
| Maintainability | Build checks, contract validation, and architecture review |
| Usability | Acceptance walkthrough using use cases |
