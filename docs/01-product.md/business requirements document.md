# Business Requirements Document
## Financial Reconciliation Platform

| Field | Value |
|---|---|
| Status | Draft |
| Version | 0.1 |
| Owner | Ivan Rylev |

## 1. Purpose
The purpose of this project is to help companies which are engaged in financial transactions and close areas improve the qulity of services and reach the high accurancy in their data.

## 2. Background and Business Problem
1. Organizations operating in the financial sector struggle with comparing payment-provider reports with internal payment records. It's very time consuming and doesn't provide timely visibility into missing or inconsistent transactions. So the processes are inefficient which make companies lose profit.
The main problems organizations face due to the unreconciled transactions are the following:
2. Financial loses caused by discrepancies in transactions records (missing, duplicated or incorrect data)
3. Increasing dependence on manual reconciliation and spreadsheets.
4. Growth in operational costs proportional to transaction volume.
5. Inaccurate financial and operational reporting based on inconsistent source data.

## 3. Business Objectives
1. Quilty of service improvement by means of keeping all the financial transactions data consistent over every step of its handling.
2. Automatically reconcile payment transactions from different systems and provide operators with a list of unresolved discrepancies.

## 4. Stakeholders and Actors
Organization`s users:
1. financial operations specialist
2. financial operations manager
3. system administrator.

## 5. Current Process (As-Is)

## 6. Target Process (To-Be)

## 7. Scope

### 7.1 In Scope

### 7.2 Out of Scope

## 8. Business Process

## 9. Business Requirements

### BR-001: Collect payment records

**Description:**
The platform must receive and collect payment records (financial transactions) from multiple external systems (the Payment Provider and the Order Management System for MVP).

**Business value:**
Enables automated comparison of records held by different systems.

**Priority:** Must have

**Acceptance criteria:**
- Records from sources systems can be received and stored.
- The source of every record is identifiable.
- An unavailable or invalid record does not silently disappear.

### BR-002: Analyze transactions

**Description:**
The platform must automaticaly determine eqvivalent transactions and detect mismatches, including:
- missing
- duplicated
transactions.

**Business value:**
Reduce operational costs and time for making decision.

**Priority:** Must have

**Acceptance criteria:**
- Transactions are automaticaly marked by status - matched / mismatch.
- The rules that are used for analyzing transactions are clear described.
- reconsiliation result is got in certain time (no delay is proccessing).

### BR-003: Reconciliation rules

**Description:**
The platform must support multiple rules to reconcile transactions.

**Business value:**
Support the difficult logic of reconsiliation from different sources.

**Priority:** Must have

**Acceptance criteria:**
- The rules may include different systems and more than two steps of processing.

### BR-004: Reconciliation rerun


## 10. Business Rules

### BRULE-001: Payment equivalence

**Rule:**
Two source records represent the same payment when ...

## 11. Discrepancy Types

### 11.1 Missing payment
### 11.2 Amount mismatch
### 11.3 Duplicate payment

## 12. Discrepancy Lifecycle

## 13. Reporting and Audit Requirements

## 14. Business Success Metrics

## 15. Assumptions and Constraints
1. Transactions data must be immutable: once it in a system, nobody could change it. Transaction must processed as it's sent in a system.

## 16. Risks

## 17. Open Questions
refunds;
chargebacks;
commissions;
settlement reconciliation;
configurable matching rules;
multiple currencies;
machine learning;
multiple tenants;
real bank integrations;
complex access control;
Kubernetes;
high availability.

## 18. Glossary
