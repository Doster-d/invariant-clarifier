# Tasks

## 1. Requirement-to-property generation

- [x] 1.1 Implement a traceable property-set model for a requirement revision.
- [x] 1.2 Generate applicability, sufficiency, and CEL predicate expressions.
- [x] 1.3 Validate missing revisions, expressions, shapes, and traceability links.

## 2. ATDD verification generation

- [x] 2.1 Generate an ATDD wrapper linked to requirement and SVC IDs.
- [x] 2.2 Execute the wrapper on return, expected-exception, and error cases.
- [x] 2.3 Record diagnostics and preserve the generated set revision.

## 3. Completeness and technical readiness

- [x] 3.1 Define readiness records for missing and invalid set elements.
- [x] 3.2 Block implementation when readiness is incomplete or invalid.
- [x] 3.3 Verify complete, incomplete, and technically invalid sets.
- [x] 3.4 Create G2 authorization bound to scope, requirement revisions, basis, and checks.

## 4. Interpretation comparison and clarification

- [x] 4.1 Reuse deterministic evaluation and distinguishing selection.
- [x] 4.2 Preserve accept, reject, defer, and propose with source and basis.
- [x] 4.3 Record comparison evidence and prevent all-candidates conflicts.

## 5. Persistence and artifact revisions

- [x] 5.1 Persist property, readiness, comparison, decision, and approval revisions.
- [x] 5.2 Update related requirement, verification, change, and decision artifacts.
- [x] 5.3 Add restart and revision-conflict tests for the generated flow.

## 6. Verification and handoff

- [x] 6.1 Add Reqstool annotations and SVC coverage for CORE_APP_0001, CORE_APP_0001.1,
  CORE_APP_0001.2, CORE_APP_0001.3, CORE_APP_0001.4, CORE_APP_0002, CORE_APP_0002.1,
  CORE_APP_0002.2, CORE_APP_0002.3, CORE_APP_0003, CORE_APP_0003.1, CORE_APP_0003.2,
  and CORE_APP_0003.3.
- [x] 6.2 Run unit, integration, OpenSpec, and Reqstool structural checks.
- [ ] 6.3 Document the manual acceptance boundary for the client change.
