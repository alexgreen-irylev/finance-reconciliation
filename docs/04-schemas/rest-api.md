# REST API Contract

This document defines the HTTP API exposed through the API Gateway (`/api/v1`) for specialist queries, discrepancy investigations, operator retry actions, authentication, and service operational probes.

Related documents:
- [Functional Requirements](../02-requirements/functional-requirements.md) (`FR-015`–`FR-021`)
- [Use Cases](../02-requirements/use-cases.md) (`UC-007`–`UC-009`)
- [System Design](../03-architecture/system-design.md)
- [ADR-001: Retry Routing and Dead-Letter Recovery Ownership](../03-architecture/decisions/ADR-001-retry-and-dlq-ownership.md)
- [ADR-003: Concurrency Control Between Specialist Resolutions and Late Records](../03-architecture/decisions/ADR-003-discrepancy-concurrency-control.md)

---

## 1. Global API Conventions

- **Base URL:** `/api/v1` (routed by Nginx API Gateway to `Reporting`, `Discrepancy`, and `Reconciliation`).
- **Content type:** `application/json; charset=utf-8` for all API endpoints.
- **Field & query param naming:** `snake_case` everywhere; enum values in `UPPER_SNAKE_CASE`.
- **Money & timestamps:** Exact decimal strings (`"1500.00"`), ISO-8601 timezone-aware timestamps, and `YYYY-MM-DD` dates for `reconciliation_period`.
- **Correlation ID:** Every request accepts optional `X-Correlation-ID` (UUID); if omitted, the API Gateway generates one and returns it in the `X-Correlation-ID` response header.
- **Backward compatibility:** Only additive optional response/request fields are permitted within `/api/v1`.

### Gateway Routing Table

| Path Prefix | Target Service | Required Role(s) |
|---|---|---|
| `/api/v1/auth/*` | Auth / Gateway module | Public (`login`), Authenticated (`logout`, `me`) |
| `/api/v1/periods/*` | Reporting Service | `SPECIALIST`, `OPERATOR` |
| `/api/v1/reconciliation-results*` | Reporting Service | `SPECIALIST`, `OPERATOR` |
| `/api/v1/failed-work*` | Reporting Service | `OPERATOR` |
| `/api/v1/discrepancies/*` | Discrepancy Service | `SPECIALIST`, `OPERATOR` |
| `/api/v1/reconciliation/retries/*` | Reconciliation Service | `OPERATOR` |

---

## 2. Authentication & Authorization (`FR-019`, `NFR-SEC-001`)

- All `/api/v1/*` endpoints except `POST /api/v1/auth/login` require authentication via either:
  - `Authorization: Bearer <jwt>` header (API clients), or
  - `frp_session` HTTP-only cookie (Web UI).
- Unauthenticated requests receive `401 UNAUTHENTICATED` (`UC-007` `A1`, `UC-008` `A1`).
- Authenticated users lacking the required role (e.g., `SPECIALIST` calling operator retry endpoints) receive `403 FORBIDDEN` (`UC-009` `1a`).
- MVP seeds demo users in local configuration (e.g., `specialist.anna` with role `SPECIALIST`, `operator.ivan` with roles `["SPECIALIST", "OPERATOR"]`).

---

## 3. Consistent Error Envelope

Every non-2xx error response returns this exact shape:

```json
{
  "error": {
    "code": "CONCURRENT_MODIFICATION",
    "message": "Discrepancy was updated concurrently; reload and try again.",
    "details": {
      "expected_version": 2,
      "current_version": 3
    },
    "correlation_id": "01940b2a-7777-7000-8000-444455556666"
  }
}
```

| HTTP Status | Meaning | Typical Error Codes |
|---|---|---|
| `400` | Malformed request syntax (invalid JSON, bad header format) | `MALFORMED_REQUEST` |
| `401` | Missing, expired, or invalid credentials | `UNAUTHENTICATED` |
| `403` | Authenticated user lacks required role | `FORBIDDEN` |
| `404` | Target payment group, discrepancy, or failed work not found | `NOT_FOUND` |
| `409` | State or concurrency conflict | `CONCURRENT_MODIFICATION`, `DISCREPANCY_NOW_HISTORICAL`, `RETRY_IN_PROGRESS`, `WORK_ALREADY_COMPLETED`, `IDEMPOTENCY_IN_PROGRESS` |
| `422` | Semantically invalid input or business precondition violation | `VALIDATION_ERROR`, `INVALID_PERIOD`, `INVALID_FILTER`, `IDEMPOTENCY_KEY_REUSED`, `WORK_NOT_RETRYABLE` |
| `500` | Unexpected server error (never exposes stack traces or secrets) | `INTERNAL_ERROR` |

---

## 4. Concurrency & Idempotency Rules for Write Endpoints

- **Optimistic locking (`ADR-003`):** Discrepancy write endpoints require `expected_version` in the JSON body (or matching `If-Match: "<version>"` header). Mismatches return `409 CONCURRENT_MODIFICATION` or `409 DISCREPANCY_NOW_HISTORICAL`.
- **Idempotency key:** All `POST` command endpoints (`investigations`, `resolutions`, `retries`) accept an optional `Idempotency-Key` header (recommended UUID generated once per user intent):
  - Claimed atomically via `http_idempotency_keys` primary key.
  - Same key + identical payload hash after completion → replays original response.
  - Same key + different payload hash → `422 IDEMPOTENCY_KEY_REUSED`.
  - Same key while first request is still executing → `409 IDEMPOTENCY_IN_PROGRESS`.

---

## 5. Auth Endpoints

### `POST /api/v1/auth/login`

Request:
```json
{
  "username": "specialist.anna",
  "password": "demo-password"
}
```

Response (`200 OK`):
```json
{
  "access_token": "<jwt>",
  "token_type": "bearer",
  "expires_in": 3600,
  "user": {
    "username": "specialist.anna",
    "roles": ["SPECIALIST"]
  }
}
```

### `POST /api/v1/auth/logout`
Clears the `frp_session` cookie. Response: `204 No Content`.

### `GET /api/v1/auth/me`
Response (`200 OK`): `{ "username": "specialist.anna", "roles": ["SPECIALIST"] }`.

---

## 6. Reporting Endpoints (`Reporting Service`)

### 6.1 Period Statistics (`FR-015`, `UC-007`)

`GET /api/v1/periods/{reconciliation_period}/statistics`

- Path param: `reconciliation_period` (`YYYY-MM-DD`; invalid format → `422 INVALID_PERIOD`).
- If no results exist for the period, returns `200 OK` with zero counts (`UC-007` `2a`).
- Counts each payment group **once** based on its current state; `WAITING` is not counted as a discrepancy; historical discrepancies (`is_discrepancy_active = false`) are excluded from active investigation counts.

Response (`200 OK`):
```json
{
  "reconciliation_period": "2026-12-27",
  "total_payment_groups": 1240,
  "results_by_type": {
    "WAITING": 15,
    "MATCHED": 1198,
    "MISSING": 12,
    "AMOUNT_MISMATCH": 10,
    "DUPLICATE": 5
  },
  "active_discrepancies_by_status": {
    "OPEN": 14,
    "IN_REVIEW": 6,
    "RESOLVED": 5,
    "REOPENED": 2
  },
  "historical_discrepancies_count": 3
}
```

### 6.2 List & Filter Reconciliation Results (`FR-016`, `UC-007`)

`GET /api/v1/reconciliation-results`

Query parameters:

| Parameter | Type | Default | Description |
|---|---|---|---|
| `reconciliation_period` | `YYYY-MM-DD` | Required | Target calendar day (`Europe/Moscow`). |
| `result_type` | enum | Optional | `WAITING`, `MATCHED`, `MISSING`, `AMOUNT_MISMATCH`, `DUPLICATE` |
| `investigation_status` | enum | Optional | `OPEN`, `IN_REVIEW`, `RESOLVED`, `REOPENED` (filters active discrepancies) |
| `source_system` | enum | Optional | `PPS` or `OMS` (groups containing at least one accepted record from this source) |
| `common_payment_reference` | string | Optional | Exact or prefix search on payment reference |
| `page` | int (`>= 1`) | `1` | 1-based page index |
| `page_size` | int (`1..100`) | `20` | Items per page |
| `sort_by` | enum | `evaluated_at` | `evaluated_at` \| `common_payment_reference` \| `deadline_at` |
| `sort_order` | enum | `desc` | `asc` \| `desc` |

Response (`200 OK`):
```json
{
  "data": [
    {
      "common_payment_reference": "PAY-2026-0001",
      "reconciliation_period": "2026-12-27",
      "current_result_type": "AMOUNT_MISMATCH",
      "result_version": 2,
      "deadline_at": "2026-12-29T00:00:00+03:00",
      "evaluated_at": "2026-12-27T14:30:02.240000+03:00",
      "present_sources": ["OMS", "PPS"],
      "discrepancy": {
        "discrepancy_id": "01940b2a-5400-7000-8000-cccccccccccc",
        "is_active": true,
        "investigation_status": "OPEN",
        "version": 1
      }
    }
  ],
  "pagination": {
    "page": 1,
    "page_size": 20,
    "total_items": 1,
    "total_pages": 1
  }
}
```

### 6.3 Reconciliation Result Detail & Explanation (`FR-017`, `UC-007`)

`GET /api/v1/reconciliation-results/{reconciliation_period}/{common_payment_reference}`

Response (`200 OK`):
```json
{
  "common_payment_reference": "PAY-2026-0001",
  "reconciliation_period": "2026-12-27",
  "current_result_type": "AMOUNT_MISMATCH",
  "result_version": 2,
  "rule_version": "mvp-v1",
  "deadline_at": "2026-12-29T00:00:00+03:00",
  "evaluated_at": "2026-12-27T14:30:02.240000+03:00",
  "explanation": "PPS amount (1500.00 RUB) differs from OMS amount (1450.00 RUB).",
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
    }
  ],
  "discrepancy": {
    "discrepancy_id": "01940b2a-5400-7000-8000-cccccccccccc",
    "is_active": true,
    "investigation_status": "OPEN",
    "version": 1,
    "resolution_category": null,
    "resolution_comment": null,
    "resolved_by": null,
    "resolved_at": null
  },
  "history": [
    {
      "event_id": "01940b2a-5300-7000-8000-000000000001",
      "event_category": "RECONCILIATION",
      "event_type": "RECONCILIATION_RESULT_RECORDED",
      "summary": "Classified as WAITING (PPS received; OMS pending before deadline)",
      "actor": "system:reconciliation-service",
      "event_time": "2026-12-27T14:30:01.200000+03:00"
    },
    {
      "event_id": "01940b2a-5300-7000-8000-000000000004",
      "event_category": "RECONCILIATION",
      "event_type": "RECONCILIATION_RESULT_RECORDED",
      "summary": "Classified as AMOUNT_MISMATCH (PPS 1500.00 RUB vs OMS 1450.00 RUB)",
      "actor": "system:reconciliation-service",
      "event_time": "2026-12-27T14:30:02.240000+03:00"
    }
  ]
}
```

### 6.4 List Failed Work (`UC-009` steps 1–2, `OPERATOR` role)

`GET /api/v1/failed-work?status=FAILED_ELIGIBLE&reconciliation_period=2026-12-27&page=1&page_size=20`

Response (`200 OK`): Paginated list of failed reconciliation items (`failed_work_id`, `service_name`, `common_payment_reference`, `reconciliation_period`, `status`, `is_retryable`, `attempt_count`, `failure_code`, `failure_reason`, `last_event_time`).

---

## 7. Discrepancy Endpoints (`Discrepancy Service`, `FR-018`, `UC-008`)

### 7.1 Get Discrepancy

`GET /api/v1/discrepancies/{discrepancy_id}`

Returns `200 OK` with header `ETag: "<version>"` and full discrepancy state + investigation history.

### 7.2 Start Investigation (`OPEN` / `REOPENED` → `IN_REVIEW`)

`POST /api/v1/discrepancies/{discrepancy_id}/investigations`

Headers: `Idempotency-Key: <uuid>` (optional), `If-Match: "<version>"` (optional alternative to `expected_version`).

Request:
```json
{
  "expected_version": 1
}
```

Response (`200 OK`, header `ETag: "2"`):
```json
{
  "discrepancy_id": "01940b2a-5400-7000-8000-cccccccccccc",
  "is_active": true,
  "investigation_status": "IN_REVIEW",
  "version": 2,
  "latest_result_version": 2,
  "updated_at": "2026-12-27T15:02:00+03:00"
}
```

- If already `IN_REVIEW` with matching `expected_version` and `is_active = true`: returns `200 OK` without error (`UC-008` `3a`).
- If discrepancy became historical (`MATCHED`): returns `409 DISCREPANCY_NOW_HISTORICAL` (`UC-008` `7a`).

### 7.3 Resolve Discrepancy (`OPEN` / `REOPENED` / `IN_REVIEW` → `RESOLVED`)

`POST /api/v1/discrepancies/{discrepancy_id}/resolutions`

Headers: `Idempotency-Key: <uuid>` (optional), `If-Match: "<version>"` (optional alternative to `expected_version`).

Request:
```json
{
  "expected_version": 2,
  "resolution_category": "SOURCE_SYSTEM_ERROR",
  "resolution_comment": "Confirmed fee deduction mismatch in OMS export; ticket OMS-412 filed."
}
```

- Validation (`UC-008` `6a`): `resolution_category` must be a valid enum value; `resolution_comment` must be a non-empty trimmed string (1–2000 chars); otherwise `422 VALIDATION_ERROR`.
- Concurrency (`ADR-003`, `UC-008` `7a`/`7b`): `409 DISCREPANCY_NOW_HISTORICAL` if `is_active = false`; `409 CONCURRENT_MODIFICATION` if `version != expected_version`.

Response (`200 OK`, header `ETag: "3"`):
```json
{
  "discrepancy_id": "01940b2a-5400-7000-8000-cccccccccccc",
  "is_active": true,
  "investigation_status": "RESOLVED",
  "version": 3,
  "latest_result_version": 2,
  "resolution_category": "SOURCE_SYSTEM_ERROR",
  "resolution_comment": "Confirmed fee deduction mismatch in OMS export; ticket OMS-412 filed.",
  "resolved_by": "specialist.anna",
  "resolved_at": "2026-12-27T15:10:00+03:00"
}
```

---

## 8. Reconciliation Recovery Endpoint (`Reconciliation Service`, `FR-021`, `UC-009`)

### `POST /api/v1/reconciliation/retries/{failed_work_id}`

- **Authorization:** Requires `OPERATOR` role (`403 FORBIDDEN` otherwise, `UC-009` `1a`).
- **Headers:** `Idempotency-Key: <uuid>` (optional).
- **Body:** Empty `{}` (or optional `{"reason": "string"}` for audit trail).

Outcomes:
- **`200 OK` (retry succeeded):**
```json
{
  "failed_work_id": "01940b2a-5500-7000-8000-dddddddddddd",
  "status": "COMPLETED",
  "attempt_count": 4,
  "payment_group": {
    "common_payment_reference": "PAY-2026-0042",
    "reconciliation_period": "2026-12-27",
    "current_result_type": "MATCHED",
    "result_version": 2
  }
}
```
- **`409 WORK_ALREADY_COMPLETED`:** Work was already completed earlier (`UC-009` `4a`; `error.details` includes current result).
- **`422 WORK_NOT_RETRYABLE`:** Work is marked `FAILED_NON_RETRYABLE` (`UC-009` `4b`).
- **`409 RETRY_IN_PROGRESS`:** Another retry is already running (`UC-009` `4c`).
- **`502` / `500` with `RETRY_FAILED`:** Retry failed again; `failed_work` remains `FAILED_ELIGIBLE` with incremented `attempt_count` (`UC-009` `7a`).

---

## 9. Service Operational Endpoints (`NFR-OBS-001`, `NFR-OBS-002`)

Exposed directly on each microservice container (not publicly routed to specialists via Nginx):

| Endpoint | Success | Failure | Checks |
|---|---|---|---|
| `GET /health/live` | `200 {"status": "alive"}` | Process down | Event loop responsive |
| `GET /health/ready` | `200 {"status": "ready", "db": "ok", "kafka": "ok"}` | `503 {"status": "not_ready", ...}` | DB connectivity + Kafka consumer/producer connected |
| `GET /metrics` | `200` (Prometheus text format) | — | Intake outcomes, result counts, failures, retries, processing latency histograms, waiting deadline backlog, DLT count, consumer lag |
