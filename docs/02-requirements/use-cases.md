# Use Cases

These use cases define end-to-end behavior (interactions and outcomes) required for development and acceptance test.
Terminology is defined in [Terms and Definitions](../01-product/terms-and-definitions.md).

## Format description

Each use case contains:

- a goal and scope;
- primary and supporting actors;
- a trigger;
- preconditions;
- a main success scenario;
- alternative and exception flows;
- success and failure guarantees;
- related requirements.

Numbered alternatives refer to a step in the main scenario. For example,
`3a` is an alternative to step 3.

## UC-001: Accept a Source Payment Record

**Goal:** Accept a valid record (from PPS or OMS in MVP) and make it available for
reconciliation.

**Scope:** Source record processing

**Trigger:** A source system submits a payment record.

**Preconditions:**

- The source identifies itself (as PPS or OMS).
- The platform is able to receive the request.

**Main success scenario:**

1. The source submits a payment record.
2. The platform identifies the source and source record identifier.
3. The platform validates the required attributes and formats.
4. The platform confirms that the source record identity has not been accepted
   previously.
5. The platform stores the original record values and receipt time.
6. The platform appends an acceptance entry to the audit history.
7. The platform makes the record eligible for automated reconciliation and start the proccess (changes the record status?).
8. The platform confirms that the record was accepted.

**Alternative and exception flows:**

- **2a. Unsupported source:** The platform rejects the input, returns an
  unsupported-source reason, and does not reconcile it (and store the input data?).
- **3a. Invalid record:** The platform rejects the input, retains its receipt
  time and rejection reason, and does not reconcile it.
- **4a. Identical record already accepted:** Continue with
  [UC-002](#uc-002-handle-repeated-delivery).
- **4b. Same identity with different values:** The platform rejects the new
  input as an identity conflict and preserves the previously accepted record.
- **5a. Persistence fails:** The platform does not confirm acceptance. The
  failure remains observable and the source may submit the record again.

**Success guarantee:**

- Exactly one immutable accepted record exists for the source record identity.
- The record is eligible for reconciliation.
- Acceptance is auditable.

**Failure guarantee:**

- Rejected input does not participate in reconciliation.
- No partially accepted record is reported as successfully accepted.

**Related requirements:** FR-001–FR-006, FR-020

## UC-002: Handle Repeated Delivery

**Goal:** Accept repeated delivery without duplicating business data or
changing reconciliation results.

**Scope:** Source record processing

**Trigger:** A source submits a record whose source record identity has already
been accepted.

**Preconditions:**

- A source payment record with the submitted identity already exists.

**Main success scenario:**

1. The source submits the record again.
2. The platform finds the accepted record with the same identity.
3. The platform confirms that the submitted values equal the accepted values.
4. The platform records the repeated-delivery occurrence in the audit history.
5. The platform returns a successful idempotent outcome (returns to who?).

**Alternative and exception flows:**

- **3a. Values differ:** The platform rejects the input as an identity
  conflict, preserves the accepted record, and records the conflict.
- **4a. Audit persistence fails:** The platform reports a processing failure
  and does not create another source record or reconciliation result.

**Success guarantee:**

- Only one source payment record exists for the identity.
- No additional payment group, result, discrepancy, or statistics count is
  created.

**Failure guarantee:**

- The originally accepted record and current reconciliation result remain
  unchanged.

**Related requirements:** FR-004, FR-020

## UC-003: Reconcile Matching Records

**Goal:** Classify equivalent records (from PPS and OMS) with equal amounts as
matched.

**Scope:** Automated reconciliation

**Trigger:** Acceptance of a record causes a payment group (??? explain) to contain one PPS
record and one OMS record (for rules in MVP).

**Preconditions:**

- Both records are valid and accepted.
- Both records have the same common payment reference and reconciliation
  period.
- Each source contributes exactly one record to the payment group.

**Main success scenario:**

1. The platform loads the payment group affected by the accepted record.
2. The platform confirms that the group does not contain duplicate records.
3. The platform confirms that one record exists from each source.
4. The platform compares the payment amounts.
5. The platform determines that the amounts are equal.
6. The platform stores `MATCHED` as the current reconciliation result.
7. The platform retains the previous result, if any, in the audit history.
8. The platform ensures that no active discrepancy exists for the matched
   result.
9. The platform updates reconciliation statistics.

**Alternative and exception flows:**

- **2a. Multiple distinct records from one source:** Continue with
  [UC-006](#uc-006-detect-duplicate-payment-records).
- **3a. One source is absent:** Continue with the waiting flow in
  [UC-005](#uc-005-detect-a-missing-counterpart-and-process-a-late-record).
- **5a. Amounts differ:** Continue with
  [UC-004](#uc-004-detect-an-amount-mismatch).
- **6a. Result persistence fails:** Continue with
  [UC-009](#uc-009-retry-failed-processing).

**Success guarantee:**

- The payment group has one current `MATCHED` result.
- The result references both source records (or a payment group as a separate object?) and the applied rule.
- The payment group has no active discrepancy.

**Failure guarantee:**

- A failed evaluation does not replace the last successfully stored result.
- The affected work remains observable and eligible for retry.

**Related requirements:** FR-006–FR-008, FR-013, FR-015, FR-017, FR-020

## UC-004: Detect an Amount Mismatch

**Goal:** Identify equivalent records (from PPS and OMS) whose amounts differ.

**Scope:** Automated reconciliation

**Trigger:** Acceptance of a record causes a payment group to contain one
record from each (compared; neccessary) source with different amounts.

**Preconditions:**

- Both records are valid and accepted.
- Both records have the same common payment reference and reconciliation
  period.
- Each source contributes exactly one record to the payment group.

**Main success scenario:**

1. The platform loads the affected payment group.
2. The platform confirms that the group does not contain duplicate records.
3. The platform compares (the PPS and OMS) amounts in each record.
4. The platform determines that the amounts differ.
5. The platform stores `AMOUNT_MISMATCH` as the current result.
6. The platform retains the previous result, if any, in the audit history.
7. The platform creates an `OPEN` discrepancy or maintains the existing active
   discrepancy.
8. The platform updates reconciliation statistics.

**Alternative and exception flows:**

- **2a. Multiple distinct records from one source:** Continue with
  [UC-006](#uc-006-detect-duplicate-payment-records).
- **4a. Amounts are equal:** Continue with
  [UC-003](#uc-003-reconcile-matching-records).
- **5a. Result persistence fails:** Continue with
  [UC-009](#uc-009-retry-failed-processing).
- **7a. A resolved discrepancy exists and the new result requires a new
  investigation:** The platform changes its investigation status to
  `REOPENED` and retains the previous resolution.

**Success guarantee:**

- The current result references both records and their amounts.
- An active discrepancy is available for investigation.

**Failure guarantee:**

- Source records and the last successfully stored result remain unchanged.
- Failed work remains observable and eligible for retry.

**Related requirements:** FR-006, FR-007, FR-009, FR-013, FR-015, FR-017,
FR-018, FR-020

## UC-005: Detect a Missing Counterpart and Process a Late Record

**Goal:** Classify a record as missing only after its deadline and recalculate
the result if new evidence arrives later.

**Scope:** Automated reconciliation

**Trigger:** A waiting payment group reaches its reconciliation deadline.

**Preconditions:**

- The payment group contains a valid record from only one source.
- Its current result is `WAITING`.

**Main success scenario:**

1. The system clock triggers deadline evaluation.
2. The platform loads the waiting payment group.
3. The platform confirms that the reconciliation deadline has passed.
4. The platform confirms that no counterpart record exists.
5. The platform stores `MISSING` as the current result.
6. The platform retains the previous `WAITING` result in the audit history.
7. The platform identifies the present source and the missing source.
8. The platform creates an `OPEN` discrepancy or maintains its active
   discrepancy.
9. The platform updates reconciliation statistics.

**Alternative and exception flows:**

- **3a. Deadline has not passed:** The platform retains `WAITING` and performs
  no discrepancy action.
- **4a. An equal-amount counterpart has arrived:** Continue with
  [UC-003](#uc-003-reconcile-matching-records).
- **4b. An unequal-amount counterpart has arrived:** Continue with
  [UC-004](#uc-004-detect-an-amount-mismatch).
- **4c. Multiple distinct same-source records exist:** Continue with
  [UC-006](#uc-006-detect-duplicate-payment-records).
- **5a. Result persistence fails:** Continue with
  [UC-009](#uc-009-retry-failed-processing).

**Extensions after a missing result:**

- **E1. Equal late counterpart arrives:** The platform accepts the record,
  recalculates the group to `MATCHED`, retains `MISSING` in history, and makes
  the previous discrepancy historical.
- **E2. Unequal late counterpart arrives:** The platform accepts the record,
  recalculates the group to `AMOUNT_MISMATCH`, and opens, maintains, or reopens
  the discrepancy as required.
- **E3. Late record creates a duplicate:** The platform recalculates the group
  to `DUPLICATE` and opens, maintains, or reopens the discrepancy as required.

**Success guarantee:**

- `MISSING` is not produced before the deadline.
- The current result reflects the latest accepted evidence.
- Earlier results and late-arrival processing remain auditable.

**Failure guarantee:**

- Failure does not remove the waiting group or its previous result.
- Failed deadline evaluation remains observable and eligible for retry.

**Related requirements:** FR-010, FR-011, FR-013–FR-015, FR-017, FR-020

## UC-006: Detect Duplicate Payment Records

**Goal:** Identify multiple distinct records from the same source in one
payment group.

**Scope:** Automated reconciliation

**Trigger:** Acceptance of a record causes a payment group to contain multiple
distinct records from the same source.

**Preconditions:**

- All involved records are valid and accepted.
- The records have the same common payment reference and reconciliation
  period.
- At least two records from one source have different source record identities.

**Main success scenario:**

1. The platform loads the affected payment group.
2. The platform groups its records by source system.
3. The platform detects multiple distinct identities from one source.
4. The platform applies duplicate classification before amount comparison.
5. The platform stores `DUPLICATE` as the current result.
6. The platform links all involved records and identifies the duplicated
   source.
7. The platform retains the previous result, if any, in the audit history.
8. The platform creates an `OPEN` discrepancy or maintains the existing active
   discrepancy.
9. The platform updates reconciliation statistics.

**Alternative and exception flows:**

- **3a. The same identity was delivered repeatedly:** Continue with
  [UC-002](#uc-002-handle-repeated-delivery); do not classify it as a
  duplicate.
- **3b. No source has multiple distinct identities:** Continue with
  UC-003, UC-004, or UC-005 according to counterpart and amount conditions.
- **5a. Result persistence fails:** Continue with
  [UC-009](#uc-009-retry-failed-processing).
- **8a. A resolved discrepancy exists and the duplicate requires a new
  investigation:** The platform changes the investigation status to
  `REOPENED` and retains the previous resolution.

**Success guarantee:**

- The payment group has one current `DUPLICATE` result.
- All involved records and the duplicated source are visible.
- An active discrepancy is available for investigation.

**Failure guarantee:**

- No accepted source record or previous result is lost.
- Failed work remains observable and eligible for retry.

**Related requirements:** FR-004, FR-006, FR-007, FR-012, FR-013, FR-015,
FR-017, FR-018, FR-020

## UC-007: Review Results and Statistics

**Goal:** Review reconciliation performance and find results that require
attention.

**Scope:** Result review

**Trigger:** The specialist opens the reconciliation results interface.

**Preconditions:**

- The specialist is authenticated.

**Main success scenario:**

1. The specialist selects a reconciliation period.
2. The platform shows current-result counts by result type.
3. The platform shows discrepancy counts by investigation status.
4. The specialist specifies optional result filters.
5. The platform lists results matching the period and filters.
6. The specialist selects a result.
7. The platform shows the current result, source records, compared values,
   applied rules, deadline, history, and relevant rejection or failure reasons.

**Alternative and exception flows:**

- **1a. Period is invalid:** The platform explains the validation error and
  asks for a valid period.
- **2a. No results exist for the period:** The platform shows zero counts and
  an empty list; this is not treated as an error.
- **4a. Filters are invalid:** The platform explains the validation error and
  does not apply the invalid filters.
- **5a. No results match the filters:** The platform shows an empty list while
  preserving the selected filters.
- **6a. The selected result no longer exists or is unavailable:** The platform
  explains that it cannot display the result and returns to the list.
- **A1. The actor is not authenticated:** The platform denies access and does
  not expose reconciliation data.

**Success guarantee:**

- Counts represent current results and count each payment group once.
- The specialist can trace a result to its evidence and history.

**Failure guarantee:**

- Invalid input does not alter reconciliation data.
- Reconciliation information is not exposed to an unauthenticated actor.

**Related requirements:** FR-015–FR-017, FR-019

## UC-008: Investigate and Resolve a Discrepancy

**Goal:** Record an explainable operational conclusion for a discrepancy.

**Scope:** Discrepancy management

**Trigger:** The specialist selects an active discrepancy.

**Preconditions:**

- The specialist is authenticated.
- The discrepancy has status `OPEN`, `REOPENED`, or `IN_REVIEW`.

**Main success scenario:**

1. The platform shows the current result, related source records, applied
   rules, and investigation history.
2. The specialist starts the investigation.
3. The platform changes `OPEN` or `REOPENED` to `IN_REVIEW` and records the
   actor and time.
4. The specialist examines the available evidence.
5. The specialist selects a resolution category and enters a comment.
6. The platform validates the resolution information.
7. The platform changes the investigation status to `RESOLVED`.
8. The platform records the resolution category, comment, actor, and time in
   the audit history.
9. The platform shows the completed resolution.

**Alternative and exception flows:**

- **2a. The specialist knows the cause without a separate investigation
  phase:** The specialist proceeds directly from `OPEN` or `REOPENED` to step
  5.
- **3a. The discrepancy is already `IN_REVIEW`:** The platform retains its
  status and continues with step 4.
- **6a. Category or comment is missing:** The platform explains the validation
  error, retains the current investigation status, and does not create a
  resolution.
- **7a. New evidence has made the current result `MATCHED`:** The platform
  makes the discrepancy historical and does not apply an obsolete active-case
  transition.
- **7b. New discrepant evidence invalidates an earlier completed
  investigation:** The platform changes the status to `REOPENED`, retains the
  earlier resolution, and allows a new investigation.
- **A1. The actor is not authenticated:** The platform denies access and
  records no manual action.

**Success guarantee:**

- The discrepancy is `RESOLVED`.
- The resolution and every status transition are auditable.
- Source records and the automated reconciliation result are unchanged by the
  manual resolution.

**Failure guarantee:**

- Invalid or obsolete actions do not overwrite source records, automated
  results, or existing audit history.

**Related requirements:** FR-017–FR-020

## UC-009: Retry Failed Processing

**Goal:** Complete failed reconciliation processing without duplicating
business data or changing a previously correct result.

**Scope:** Reconciliation recovery

**Trigger:** The operator requests retry of failed reconciliation work.

**Preconditions:**

- A source record was accepted.
- A later reconciliation step failed and the failure was recorded.
- The work is eligible for retry.
- The operator is authorized to retry processing.

**Main success scenario:**

1. The operator selects the failed work.
2. The platform shows the affected source record or payment group, failure
   reason, and retry status.
3. The operator requests a retry.
4. The platform confirms that the work remains eligible for retry.
5. The platform resumes processing for the same source record and payment
   group.
6. The platform repeats completed steps idempotently and performs unfinished
   steps.
7. The platform stores the correct current reconciliation result.
8. The platform records the retry and successful recovery in the audit
   history.
9. The platform reports successful completion to the operator.

**Alternative and exception flows:**

- **1a. The actor is not authorized:** The platform denies the action and does
  not start processing.
- **4a. Work has already completed:** The platform does not process it again
  and shows the current successful result.
- **4b. Work is not retryable:** The platform explains the reason and does not
  start processing.
- **4c. Another retry is already in progress:** The platform does not start
  concurrent duplicate work and shows the current retry status.
- **7a. The retry fails:** The platform retains the latest failure information,
  does not duplicate business data, and keeps retryable work eligible for
  another authorized retry.

**Success guarantee:**

- One accepted source record and one current result exist for the affected
  business identity.
- The result is the same as it would be after uninterrupted processing with
  the same evidence.
- The original failure and recovery are auditable.

**Failure guarantee:**

- A failed or repeated retry does not duplicate source records, current
  results, discrepancies, or statistics.
- The last successfully stored result remains available.

**Related requirements:** FR-004, FR-006, FR-020, FR-021;
NFR-REL-001–NFR-REL-005

## Acceptance Matrix (is it neccessary?)

| Scenario | Current result | Discrepancy |
|---|---|---|
| One record before deadline | `WAITING` | None |
| One record after deadline | `MISSING` | `OPEN` |
| Equivalent records, equal amounts | `MATCHED` | None |
| Equivalent records, unequal amounts | `AMOUNT_MISMATCH` | `OPEN` |
| Multiple same-source records in one group | `DUPLICATE` | `OPEN` |
| Identical delivery repeated | Unchanged | Unchanged |
| Equal counterpart arrives after missing | `MATCHED` | Historical only |
| Unequal counterpart arrives after missing | `AMOUNT_MISMATCH` | Open or reopened |
| Retry after transient failure | Same as uninterrupted processing | No duplicate |
