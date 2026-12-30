# Financial Reconciliation Platform Documentation

The Financial Reconciliation Platform is a pet project built for educational purposes.

This directory contains the documentation set for the system:

| Area | Document | Purpose |
|---|---|---|
| Product | [Business Requirements Document](01-product/business-requirements-document.md) | Defines business scope, rules, outcomes, and assumptions. |
| Product | [Terms and definitions](01-product/terms-and-definitions.md) | Defines the authoritative terminology used in the MVP documentation. |
| Requirements | [Functional requirements](02-requirements/functional-requirements.md) | Defines observable system behavior and traces it to business requirements. |
| Requirements | [Non-functional requirements](02-requirements/non-functional-requirements.md) | Defines measurable MVP quality targets and verification methods. |
| Requirements | [Use cases](02-requirements/use-cases.md) | Defines end-to-end acceptance scenarios. |
| Architecture | [System Design](03-architecture/system-design.md) | Describes the Kafka-based microservice architecture, components, and communication. |
| Schemas | [Kafka event schemas](04-schemas/kafka-events.md) | Defines Kafka topics, partition keys, event envelope, JSON payloads, and DLT headers. |
| Schemas | [Database schemas](04-schemas/database-schemas.md) | Defines PostgreSQL DDL tables, constraints, inbox/outbox, and indexes for all 5 isolated databases. |
| Schemas | [Database data model](04-schemas/database-data-model.md) | Describes the logical layer (entities, ER diagrams, keys, invariants) and physical layer (PostgreSQL types, mutability, locking, index strategy). |
| Delivery | [Development plan](05-delivery/development-plan.md) | Incremental build plan (Phases 0–5), Antigravity execution strategy, and kickoff prompt for the next agent. |
| Schemas | [REST API contract](04-schemas/rest-api.md) | Defines `/api/v1` endpoints, auth, error envelope, optimistic locking, and idempotency keys. |

## Architecture Decision Records (ADRs)

| ADR | Decision | Status |
|---|---|---|
| [ADR-001](03-architecture/decisions/ADR-001-retry-and-dlq-ownership.md) | Retry routing and dead-letter recovery ownership | Accepted |
| [ADR-002](03-architecture/decisions/ADR-002-reporting-out-of-order-resilience.md) | Out-of-order cross-topic resilience in Reporting | Accepted |
| [ADR-003](03-architecture/decisions/ADR-003-discrepancy-concurrency-control.md) | Concurrency control between specialist resolutions and late records | Accepted |
| [ADR-004](03-architecture/decisions/ADR-004-midnight-boundary-tradeoff.md) | Strict calendar-day partitioning and midnight boundary trade-off | Accepted |
| [ADR-005](03-architecture/decisions/ADR-005-mvp-local-topology-and-shared-library.md) | MVP local deployment topology and shared infrastructure library *(MVP study only — non-production)* | Accepted |
| [ADR-006](03-architecture/decisions/ADR-006-technology-stack.md) | MVP technology stack | Accepted |
