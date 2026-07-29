# MVP Business Case

## Case

A marketplace receives payment records from a payment provider and its internal
order management system. The organization needs to compare both sources and
identify matched, missing, duplicated, and amount-mismatched records.

## MVP Hypothesis

If routine comparison is automated and every result is explainable, a financial
operations specialist can focus on investigating exceptions rather than
manually comparing all records.

## MVP Slice

- two simulated source systems;
- one transaction type: payment;
- one currency: RUB;
- a shared payment reference;
- one fixed matching rule;
- daily reconciliation periods;
- matched, missing, duplicate, and amount-mismatch results;
- discrepancy review and resolution;
- statistics and audit history.

## Validation

The hypothesis is validated when the acceptance scenarios defined in the use
cases produce correct, traceable results; repeated delivery and retry do not
change business outcomes; and a specialist can investigate discrepancies
without a spreadsheet.

```mermaid
flowchart LR
    PPS[Payment Provider System] -->|Payment records| FRP[Financial Reconciliation Platform]
    OMS[Order Management System] -->|Payment records| FRP
    FRP --> MATCHED[Matched results]
    FRP --> DISCREPANCIES[Discrepancies]
    OPS[Financial operations specialist] -->|Investigates and resolves| DISCREPANCIES
```
