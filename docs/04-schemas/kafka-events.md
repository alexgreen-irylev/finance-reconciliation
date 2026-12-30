# Kafka Event Schemas

This document defines the Kafka topics, partitioning keys, standard event envelope, backward-compatibility rules, and JSON payload contracts for the Financial Reconciliation Platform MVP.

Related documents:
- [System Design](../03-architecture/system-design.md)
- [ADR-001: Retry Routing and Dead-Letter Recovery Ownership](../03-architecture/decisions/ADR-001-retry-and-dlq-ownership.md)
- [ADR-002: Out-of-Order Cross-Topic Resilience in Reporting](../03-architecture/decisions/ADR-002-reporting-out-of-order-resilience.md)
- [ADR-004: Strict Calendar-Day Partitioning and Midnight Boundary Trade-off](../03-architecture/decisions/ADR-004-midnight-boundary-tradeoff.md)
- [ADR-006: MVP Technology Stack](../03-architecture/decisions/ADR-006-technology-stack.md)

---

## 1. Global Conventions

- **Serialization:** UTF-8 JSON validated at service boundaries by Pydantic v2 / JSON Schema.
- **Field naming:** `snake_case` for all keys; `UPPER_SNAKE_CASE` for all enum values.
- **Monetary amounts:** String-encoded exact decimal with at most 2 fractional digits (e.g., `"1250.50"`, never JSON floats). Currency is `"RUB"` in MVP.
- **Timestamps:** ISO-8601 strings with explicit timezone offset or `Z` (e.g., `"2026-12-27T14:30:00+03:00"`). Naive timestamps are rejected.
- **Reconciliation period:** Calendar date string `YYYY-MM-DD` in `Europe/Moscow` (`UTC+3`), derived from `occurrence_time` by `Record Intake Service` (`ADR-004`).
- **Schema evolution (backward compatibility):**
  - Only **additive optional fields** are allowed within the same `schema_version`.
  - Consumers must ignore unknown fields.
  - Breaking changes (renaming/removing fields or changing types) require incrementing `schema_version` and supporting dual-read during migration.

---

## 2. Topics and Partitioning Keys

MVP local settings (`ADR-005`): `partitions = 3`, `replication_factor = 1`.

| Topic | Producer(s) | Consumer(s) | Kafka Message Key (UTF-8) | Ordering Guarantee |
|---|---|---|---|---|
| `source-payment-records` | PPS, OMS | Intake | `{source_system}:{source_record_id}` | Per source-record identity |
| `record-intake-outcomes` | Intake | PPS, OMS, Reporting, Audit | `{source_system}:{source_record_id}` | Per source-record identity |
| `accepted-source-records` | Intake | Reconciliation, Reporting, Audit | `{common_payment_reference}\|{reconciliation_period}` | Per payment group |
| `reconciliation-results` | Reconciliation | Discrepancy, Reporting, Audit | `{common_payment_reference}\|{reconciliation_period}` | Per payment group |
| `discrepancy-events` | Discrepancy | Reporting, Audit | `{common_payment_reference}\|{reconciliation_period}` | Per payment group |
| `processing-events` | Intake, Reconciliation, Discrepancy | Reporting, Audit | `{business_key}` (group key or source key) | Per affected subject |
| `accepted-source-records.dlt` | Reconciliation | Ops / Inspection | Original message key | Mirrors failed input |

> **Cross-topic note (`ADR-002`):** Ordering is guaranteed **only within a single partition of a single topic**, never across different topics.

---

## 3. Standard Event Envelope

Every platform-produced event (all topics except raw external `source-payment-records`, which uses a simplified input contract) wraps its payload in this envelope:

```json
{
  "event_id": "01940b2a-7c1d-7b32-9a10-4f8e1a2b3c4d",
  "event_type": "RECONCILIATION_RESULT_RECORDED",
  "schema_version": 1,
  "event_time": "2026-12-27T14:30:05.120000+03:00",
  "correlation_id": "01940b2a-6001-7000-8000-111122223333",
  "producer": "reconciliation-service",
  "business_key": "PAY-2026-0001|2026-12-27",
  "payload": {}
}
```

| Field | Type | Required | Description |
|---|---|---|---|
| `event_id` | UUID string | Yes | Unique per event; used as the consumer inbox deduplication key. |
| `event_type` | string (`UPPER_SNAKE`) | Yes | Specific event name within the topic. |
| `schema_version` | integer (`>= 1`) | Yes | Payload schema version (`1` for MVP). |
| `event_time` | ISO-8601 string (tz-aware) | Yes | When the producing service recorded the business event. |
| `correlation_id` | UUID string | Yes | Stable identifier propagated across intake, reconciliation, discrepancy, and audit logs. |
| `producer` | string | Yes | Service identifier (`record-intake-service`, `reconciliation-service`, `discrepancy-service`). |
| `business_key` | string | Yes | Matches the Kafka partition key for traceability. |
| `payload` | object | Yes | Topic- and `event_type`-specific data. |

---

## 4. Shared Enums

- `source_system`: `"PPS"` | `"OMS"`
- `intake_outcome_type`: `"ACCEPTED"` | `"REJECTED_INVALID"` | `"REJECTED_UNSUPPORTED_SOURCE"` | `"REDELIVERED_IDENTICAL"` | `"REJECTED_CONFLICT"` | `"FAILED"`
- `result_type`: `"WAITING"` | `"MATCHED"` | `"MISSING"` | `"AMOUNT_MISMATCH"` | `"DUPLICATE"`
- `investigation_status`: `"OPEN"` | `"IN_REVIEW"` | `"RESOLVED"` | `"REOPENED"`
- `resolution_category`: `"SOURCE_SYSTEM_ERROR"` | `"PROVIDER_DELAY"` | `"DUPLICATE_CONFIRMED"` | `"MANUAL_ADJUSTMENT"` | `"FALSE_POSITIVE"` | `"OTHER"`
- `processing_event_type`: `"PROCESSING_FAILED"` | `"RETRY_STARTED"` | `"RETRY_SUCCEEDED"` | `"RETRY_FAILED"`

---

## 5. Topic Payload Schemas

### 5.1 `source-payment-records` (External Input)

- **Key:** `{source_system}:{source_record_id}` (if malformed/missing in raw input, Intake still parses and emits a `REJECTED_*` outcome; never silently drops per `NFR-REL-001`).
- **Validation rules (`FR-001`–`FR-003`):**
  - `source_system` must be `"PPS"` or `"OMS"`.
  - `source_record_id` and `common_payment_reference` must be non-empty trimmed strings (1–128 chars).
  - `amount` must be a strictly positive decimal (`> 0`) with at most 2 decimal places.
  - `currency` must be `"RUB"`.
  - `occurrence_time` and `source_produced_time` must include explicit timezone offsets.

```json
{
  "event_id": "01940b2a-5000-7000-8000-000000000001",
  "schema_version": 1,
  "correlation_id": "01940b2a-6001-7000-8000-111122223333",
  "source_system": "PPS",
  "source_record_id": "pps-tx-987654",
  "common_payment_reference": "PAY-2026-0001",
  "amount": "1500.00",
  "currency": "RUB",
  "occurrence_time": "2026-12-27T14:29:50+03:00",
  "source_produced_time": "2026-12-27T14:29:52+03:00"
}
```

---

### 5.2 `record-intake-outcomes`

- **Key:** `{source_system}:{source_record_id}` (or `UNKNOWN:{event_id}` if source identity could not be extracted).
- **Event types:** `RECORD_ACCEPTED`, `RECORD_REJECTED`, `RECORD_REDELIVERED`, `RECORD_CONFLICT`, `RECORD_INTAKE_FAILED`.

```json
{
  "event_id": "01940b2a-5100-7000-8000-000000000002",
  "event_type": "RECORD_REJECTED",
  "schema_version": 1,
  "event_time": "2026-12-27T14:30:01.050000+03:00",
  "correlation_id": "01940b2a-6001-7000-8000-111122223333",
  "producer": "record-intake-service",
  "business_key": "PPS:pps-tx-bad-1",
  "payload": {
    "source_event_id": "01940b2a-5000-7000-8000-000000000099",
    "source_system": "PPS",
    "source_record_id": "pps-tx-bad-1",
    "common_payment_reference": "PAY-2026-0009",
    "reconciliation_period": null,
    "outcome": "REJECTED_INVALID",
    "reason_code": "INVALID_AMOUNT",
    "reason_message": "amount must be positive with at most two decimal places",
    "receipt_time": "2026-12-27T14:30:01.010000+03:00"
  }
}
```

| Payload Field | Type | Nullable | Notes |
|---|---|---|---|
| `source_event_id` | UUID string | Yes | Original `event_id` from input message if parseable. |
| `source_system` | string | Yes | Raw source system string from input. |
| `source_record_id` | string | Yes | Raw source record ID from input. |
| `common_payment_reference` | string | Yes | Included when parseable so `Reporting` can link rejections to a payment reference (`FR-017`). |
| `reconciliation_period` | `YYYY-MM-DD` | Yes | Populated when `occurrence_time` is valid. |
| `outcome` | `intake_outcome_type` | No | Final intake classification. |
| `reason_code` | string | Yes | Machine-readable code for rejections/conflicts/failures (null on `ACCEPTED`/`REDELIVERED_IDENTICAL`). |
| `reason_message` | string | Yes | Human-readable explanation. |
| `receipt_time` | ISO-8601 (tz-aware) | No | Platform receipt timestamp. |

---

### 5.3 `accepted-source-records`

- **Key:** `{common_payment_reference}|{reconciliation_period}`
- **Event type:** `SOURCE_RECORD_ACCEPTED`
- **Guarantee:** Emitted **once** per unique `(source_system, source_record_id)` via Intake's transactional outbox (never emitted on repeated identical delivery or conflict).

```json
{
  "event_id": "01940b2a-5200-7000-8000-000000000003",
  "event_type": "SOURCE_RECORD_ACCEPTED",
  "schema_version": 1,
  "event_time": "2026-12-27T14:30:01.100000+03:00",
  "correlation_id": "01940b2a-6001-7000-8000-111122223333",
  "producer": "record-intake-service",
  "business_key": "PAY-2026-0001|2026-12-27",
  "payload": {
    "accepted_record_id": "01940b2a-5200-7000-8000-aaaaaaaaaaaa",
    "source_system": "PPS",
    "source_record_id": "pps-tx-987654",
    "common_payment_reference": "PAY-2026-0001",
    "reconciliation_period": "2026-12-27",
    "amount": "1500.00",
    "currency": "RUB",
    "occurrence_time": "2026-12-27T14:29:50+03:00",
    "source_produced_time": "2026-12-27T14:29:52+03:00",
    "receipt_time": "2026-12-27T14:30:01.010000+03:00"
  }
}
```

---

### 5.4 `reconciliation-results`

- **Key:** `{common_payment_reference}|{reconciliation_period}`
- **Event type:** `RECONCILIATION_RESULT_RECORDED`
- **Design notes (`ADR-002`, `ADR-003`):** Carries strictly increasing `result_version` per payment group and a compact `source_records` snapshot so `Discrepancy` and `Reporting` are resilient to out-of-order cross-topic arrival.

```json
{
  "event_id": "01940b2a-5300-7000-8000-000000000004",
  "event_type": "RECONCILIATION_RESULT_RECORDED",
  "schema_version": 1,
  "event_time": "2026-12-27T14:30:02.250000+03:00",
  "correlation_id": "01940b2a-6001-7000-8000-111122223333",
  "producer": "reconciliation-service",
  "business_key": "PAY-2026-0001|2026-12-27",
  "payload": {
    "payment_group_id": "01940b2a-5300-7000-8000-bbbbbbbbbbbb",
    "common_payment_reference": "PAY-2026-0001",
    "reconciliation_period": "2026-12-27",
    "result_version": 2,
    "result_type": "AMOUNT_MISMATCH",
    "previous_result_type": "WAITING",
    "trigger_reason": "RECORD_ACCEPTED",
    "rule_version": "mvp-v1",
    "deadline_at": "2026-12-29T00:00:00+03:00",
    "evaluated_at": "2026-12-27T14:30:02.240000+03:00",
    "explanation": "PPS amount (1500.00 RUB) differs from OMS amount (1450.00 RUB).",
    "present_sources": ["OMS", "PPS"],
    "missing_sources": [],
    "duplicated_sources": [],
    "comparison": {
      "pps_amount": "1500.00",
      "oms_amount": "1450.00",
      "amount_difference": "50.00",
      "currency": "RUB"
    },
    "source_records": [
      {
        "accepted_record_id": "01940b2a-5200-7000-8000-aaaaaaaaaaaa",
        "source_system": "PPS",
        "source_record_id": "pps-tx-987654",
        "amount": "1500.00",
        "currency": "RUB",
        "occurrence_time": "2026-12-27T14:29:50+03:00",
        "receipt_time": "2026-12-27T14:30:01.010000+03:00"
      },
      {
        "accepted_record_id": "01940b2a-5299-7000-8000-aaaaaaaaaaab",
        "source_system": "OMS",
        "source_record_id": "oms-ord-554433",
        "amount": "1450.00",
        "currency": "RUB",
        "occurrence_time": "2026-12-27T14:29:55+03:00",
        "receipt_time": "2026-12-27T14:30:02.100000+03:00"
      }
    ]
  }
}
```

- `trigger_reason` enum: `"RECORD_ACCEPTED"` | `"DEADLINE_EXPIRED"` | `"MANUAL_RETRY"`.
- `comparison` is nullable (populated for `MATCHED` and `AMOUNT_MISMATCH`, null for `WAITING`, `MISSING`, `DUPLICATE`).

---

### 5.5 `discrepancy-events`

- **Key:** `{common_payment_reference}|{reconciliation_period}`
- **Event types:** `DISCREPANCY_OPENED`, `DISCREPANCY_UPDATED`, `INVESTIGATION_STARTED`, `DISCREPANCY_RESOLVED`, `DISCREPANCY_REOPENED`, `DISCREPANCY_HISTORICAL`.

```json
{
  "event_id": "01940b2a-5400-7000-8000-000000000005",
  "event_type": "DISCREPANCY_RESOLVED",
  "schema_version": 1,
  "event_time": "2026-12-27T15:10:00.000000+03:00",
  "correlation_id": "01940b2a-7777-7000-8000-444455556666",
  "producer": "discrepancy-service",
  "business_key": "PAY-2026-0001|2026-12-27",
  "payload": {
    "discrepancy_id": "01940b2a-5400-7000-8000-cccccccccccc",
    "common_payment_reference": "PAY-2026-0001",
    "reconciliation_period": "2026-12-27",
    "discrepancy_version": 3,
    "latest_result_version": 2,
    "result_type": "AMOUNT_MISMATCH",
    "is_active": true,
    "investigation_status": "RESOLVED",
    "previous_status": "IN_REVIEW",
    "resolution_category": "SOURCE_SYSTEM_ERROR",
    "resolution_comment": "Confirmed fee deduction mismatch in OMS export; ticket OMS-412 filed.",
    "actor": "specialist.anna"
  }
}
```

- `discrepancy_version` matches the monotonic optimistic-locking `version` in `Discrepancy DB` (`ADR-003`), allowing `Reporting` to ignore stale events (`ADR-002`).
- `actor` is `"system:discrepancy-service"` for automated Kafka-triggered transitions (`OPEN`, `UPDATED`, `REOPENED`, `HISTORICAL`) and the authenticated username for manual specialist actions (`FR-019`, `FR-020`).

---

### 5.6 `processing-events`

- **Key:** `{business_key}` (`{common_payment_reference}|{reconciliation_period}` or `{source_system}:{source_record_id}`).
- **Event types:** `PROCESSING_FAILED`, `RETRY_STARTED`, `RETRY_SUCCEEDED`, `RETRY_FAILED`.

```json
{
  "event_id": "01940b2a-5500-7000-8000-000000000006",
  "event_type": "PROCESSING_FAILED",
  "schema_version": 1,
  "event_time": "2026-12-27T14:35:00.000000+03:00",
  "correlation_id": "01940b2a-6001-7000-8000-111122223333",
  "producer": "reconciliation-service",
  "business_key": "PAY-2026-0042|2026-12-27",
  "payload": {
    "failed_work_id": "01940b2a-5500-7000-8000-dddddddddddd",
    "service_name": "reconciliation-service",
    "source_topic": "accepted-source-records",
    "source_event_id": "01940b2a-5200-7000-8000-000000000042",
    "common_payment_reference": "PAY-2026-0042",
    "reconciliation_period": "2026-12-27",
    "status": "FAILED_ELIGIBLE",
    "is_retryable": true,
    "attempt_count": 3,
    "failure_code": "DB_TRANSIENT_TIMEOUT",
    "failure_reason": "Database write timed out after 3 backoff attempts",
    "actor": "system:reconciliation-service"
  }
}
```

---

### 5.7 Dead-Letter Topic (`<source-topic>.dlt`)

When a consumer exhausts transient retries, it publishes the original raw bytes to `<source-topic>.dlt` (for MVP: `accepted-source-records.dlt`) preserving the original Kafka message key and attaching standard Kafka headers:

| Kafka Header | Example Value | Purpose |
|---|---|---|
| `x-dlt-failed-work-id` | `01940b2a-5500-7000-8000-dddddddddddd` | Links the DLT message to the `failed_work` row in the owning service (`ADR-001`). |
| `x-dlt-service` | `reconciliation-service` | Owning service that failed to process the message. |
| `x-dlt-original-topic` | `accepted-source-records` | Source topic name. |
| `x-dlt-original-partition` | `1` | Original partition number. |
| `x-dlt-original-offset` | `4821` | Original Kafka offset. |
| `x-dlt-reason` | `DB_TRANSIENT_TIMEOUT` | Machine-readable failure reason. |
| `x-dlt-attempt-count` | `3` | Total automated attempts before dead-lettering. |
| `x-dlt-failed-at` | `2026-12-27T14:35:00+03:00` | Time message was moved to DLT. |
