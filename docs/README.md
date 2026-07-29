# Financial Reconciliation Platform Documentation

This directory contains the baselined analysis for the MVP. Read the documents
in the following order:

| Area | Document | Purpose |
|---|---|---|
| Product | [MVP business case](01-product.md/mvp-business-case.md) | Summarizes the problem, hypothesis, MVP slice, and validation approach. |
| Product | [Business Requirements Document](01-product.md/business%20requirements%20document.md) | Defines business scope, rules, outcomes, assumptions, and terminology. |
| Requirements | [Functional requirements](02-requirements/functional-requirements.md) | Defines observable system behavior and traces it to business requirements. |
| Requirements | [Non-functional requirements](02-requirements/non-functional-requirements.md) | Defines measurable MVP quality targets and verification methods. |
| Requirements | [Use cases](02-requirements/use-cases.md) | Defines end-to-end acceptance scenarios. |
| Domain | [Domain description](03-domain/domain-description.md) | Defines concepts, invariants, policies, states, and domain events. |
| Architecture | [ADR-001](04-architecture/ADR-001.md) | Separates logical domain boundaries from MVP deployment boundaries. |

## Document Authority

When documents differ, use the following precedence:

1. The Business Requirements Document is authoritative for business scope,
   rules, and terminology.
2. Functional and non-functional requirements are authoritative for observable
   behavior and quality targets.
3. Use cases illustrate acceptance behavior; they do not introduce new
   requirements.
4. The domain description interprets the requirements as a conceptual model.
5. Accepted architecture decision records govern implementation structure.

Open questions and assumptions remain explicit in their source documents. They
must not be treated as validated production requirements.

## Change Discipline

- Keep requirement and rule identifiers stable after baselining.
- Update traceability when adding, removing, or changing a requirement.
- Record expensive-to-reverse implementation decisions as ADRs.
- Supersede accepted ADRs with a new ADR instead of rewriting their history.
- Use synthetic data only; the MVP is not approved for real financial or
  personal data.
