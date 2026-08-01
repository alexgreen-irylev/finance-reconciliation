# Terms and Definitions

## Financial Reconciliation Platform

This document defines the project-specific terms used in the documentation.

## Terms

| Term | Definition |
|---|---|
| Payment | A transfer of money from a payer to a payee. The platform does not execute payments; it processes records describing them. |
| Source system | A system that provides payment records to the platform. The MVP source systems are PPS and OMS. |
| Source payment record | A source system's representation of a payment. |
| Source record identifier | An identifier assigned to a payment record by its source system. |
| Source record identity | The combination of source system and source record identifier that uniquely identifies a source payment record. |
| Common payment reference | A business identifier available in both source systems and used with the reconciliation period to match records. |
| Counterpart record | A record from the other source system that represents the same payment. Also called a corresponding record. |
| Payment group | Source payment records with the same common payment reference and reconciliation period. Reconciliation rules are applied to this group. |
| Matching rule | A business rule used to determine whether records represent the same payment. |
| Reconciliation | The process of comparing payment records from different source systems. |
| Reconciliation period | The time interval for which records are compared and statistics are calculated. The MVP uses a calendar day in the `Europe/Moscow` time zone. |
| Reconciliation deadline | The time after which a record without a counterpart may be classified as missing. |
| Reconciliation result | The platform's current automated conclusion for a payment group. |
| Discrepancy | A missing, amount-mismatch, or duplicate reconciliation result that may require investigation. |
| Repeated delivery | Receipt of a source record that has already been accepted. It is not a duplicate payment record. |
| Duplicate payment record | A distinct record from the same source system with the same common payment reference and reconciliation period as another record. |
| Late-arriving record | A source payment record received after its reconciliation deadline. |
| Investigation | A specialist's examination of a discrepancy and its supporting records. |
| Resolution | A specialist's recorded conclusion about a discrepancy. It does not change the source records or automated result. |
| Audit history | A chronological record of source-record processing, result changes, and manual discrepancy actions. |
| Idempotent processing | Processing that can be repeated with the same input without creating duplicate business data or changing the correct result. |

## Abbreviations

| Abbreviation | Meaning |
|---|---|
| BRD | Business Requirements Document |
| FRP | Financial Reconciliation Platform |
| MVP | Minimum Viable Product |
| OMS | Order Management System |
| PPS | Payment Provider System |
