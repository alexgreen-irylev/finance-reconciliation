# ADR-005: MVP Local Deployment Topology and Shared Infrastructure Library

> [!IMPORTANT]
> **Educational / MVP Study Scope Only:** This decision applies **strictly to local MVP development and educational study**. It does **not** represent a production deployment architecture. See the [MVP vs. Production Comparison](#mvp-vs-production-comparison) below for what changes in a production system.

## Status
Accepted *(MVP study scope only)*

## Date
2026-12-27

## Context
The target logical architecture defines five microservices (`Record Intake`, `Reconciliation`, `Discrepancy`, `Reporting`, `Audit`), five independent databases, an `API Gateway`, a `Web UI`, and `Kafka`.

In a solo educational pet project running on a single developer workstation via Docker Compose:
- Running five separate PostgreSQL server containers and a multi-broker Kafka cluster consumes unnecessary RAM and slows down local startup (`NFR-PORT-001`), without adding educational value to the domain or distributed-systems patterns.
- Copy-pasting identical technical boilerplate (Inbox/Outbox loop, Kafka event envelope, structured logging, health probes, Prometheus metrics) across five services introduces maintenance drag and distracts from learning core reconciliation design.

At the same time, we must **preserve real microservice boundaries** so the project accurately teaches event-driven decoupling, database-per-service isolation, and independent deployability.

## Decision
For **local MVP study only**, we adopt three pragmatic simplifications while keeping strict service boundaries:

1. **Single PostgreSQL container hosting five logically isolated databases.**
   - `docker-compose.yml` runs one PostgreSQL instance initialized with five separate databases (`intake_db`, `reconciliation_db`, `discrepancy_db`, `reporting_db`, `audit_db`) and five distinct database users.
   - Each service receives connection credentials **only for its own database**. Cross-service SQL queries, foreign keys, and shared schemas remain strictly forbidden.
2. **Single-node Kafka broker in KRaft mode + visual Kafka UI.**
   - `docker-compose.yml` runs one `apache/kafka` broker in KRaft mode (`replication-factor = 1`, `partitions = 3` per topic so partitioning behavior and consumer groups are still observable) alongside a web Kafka UI to inspect messages, keys, and consumer lag.
3. **One thin internal library (`libs/platform_common`) strictly for technical plumbing.**
   - Allowed in `libs/platform_common`: event envelope metadata schema, Transactional Inbox/Outbox base helpers, Kafka producer/consumer boilerplate, structured logging (`correlation_id`), health/readiness endpoints, and Prometheus metric helpers.
   - **Forbidden** in `libs/platform_common`: domain models, reconciliation rules, discrepancy states, service-specific database tables, or cross-service business DTO coupling.

## MVP vs. Production Comparison

| Dimension | Local MVP Study (This ADR) | Real Production System |
|---|---|---|
| **Databases** | 1 PostgreSQL container with 5 isolated logical databases & roles | Dedicated managed database instances/clusters per service with independent scaling, backups, and blast-radius isolation |
| **Kafka Cluster** | 1 KRaft broker, `replication-factor = 1`, plaintext on local Docker network | ≥ 3 brokers across availability zones, `replication-factor = 3`, `min.insync.replicas = 2`, TLS + SASL/mTLS + per-service topic ACLs |
| **Schema Management** | Versioned JSON schemas validated in code/CI | Schema Registry (e.g., Avro/Protobuf/JSON Schema) enforcing automated backward-compatibility checks |
| **Secrets & Auth** | Local `.env` file + pre-seeded demo JWT/session users | Dedicated Identity Provider (OIDC/OAuth2), Vault/KMS secret injection, short-lived certificates & RBAC |
| **Deployment** | Single `docker-compose.yml` in a monorepo | Independent CI/CD pipelines, container orchestrator (Kubernetes), autoscaling, canary/rolling deploys |
| **Shared Library** | Local workspace package in monorepo | Versioned internal package registry (or independent per-service templates) so services upgrade at their own pace without lockstep releases |

## Alternatives Considered

### Full production-like topology locally (5 Postgres containers + 3 Kafka brokers + TLS/ACL)
- **Pros:** Closer to production infrastructure operations.
- **Cons:** Heavy CPU/RAM footprint on one machine, slow startup, and high operational friction that delays implementing the actual reconciliation system.
- **Rejected for MVP:** Conflicts with `NFR-PORT-001` and educational focus.

### Collapse everything into a single monolith database and single process
- **Pros:** Fastest initial coding.
- **Cons:** Defeats the educational purpose of learning Kafka-based microservices, Inbox/Outbox, CQRS read models, and asynchronous failure handling.
- **Rejected:** Does not match `system-design.md` or learning goals.

## Consequences
- A developer can start the full platform locally with one `docker compose up` command (`NFR-PORT-001`).
- Logical isolation (database per service, Kafka-only inter-service communication) is enforced from day one, so migrating any service to a dedicated database host in a future production setup requires only changing its connection string.
- We must guard against `libs/platform_common` turning into a "shared domain monolith" during code reviews.
