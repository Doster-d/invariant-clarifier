# Tasks

## 1. Runtime and traceability foundation

- [x] 1.1 Add pinned CEL and reqstool decorator dependencies to
  `pyproject.toml` and refresh `uv.lock` with uv.
- [x] 1.2 Add the core package modules and public exports without changing the
  existing package metadata contract.
- [x] 1.3 Add `@Requirements` and `@SVCs` annotations to direct implementation
  and verification functions.

## 2. Typed domain model

- [x] 2.1 Write failing tests for JSON-compatible observations, properties,
  candidates, verdicts, evaluations, and common oracle results.
- [x] 2.2 Implement immutable domain models, validation, serialization, and
  deserialization.
- [x] 2.3 Verify the model tests and preserve diagnostics for invalid input.

## 3. Deterministic oracle evaluation

- [x] 3.1 Write failing SVC_CORE_0001 tests for P, F, U, NA, and ERROR,
  including expected target exceptions and technical failures.
- [x] 3.2 Implement the CEL adapter and evaluation order for applicability,
  sufficiency, and property predicates.
- [x] 3.3 Verify the evaluator against the control scenario and annotate the
  implementation and tests.

## 4. Distinguishing observation and clarification lifecycle

- [x] 4.1 Write failing SVC_CORE_0002 and SVC_CORE_0003 tests for scoring,
  deterministic tie-breaking, accept, reject, defer, propose, and
  all-candidates-excluded conflict.
- [x] 4.2 Implement finite-set selection and clarification response transitions
  without treating U, NA, or ERROR as semantic opposition.
- [x] 4.3 Write failing SVC_CORE_0004 tests for separate rule approval
  validation and property revision creation.
- [x] 4.4 Implement explicit general-rule approval with source, scope, basis,
  question, observation, and revision references.
- [x] 4.5 Verify the complete in-memory duplicate-removal scenario without LLM
  or external integrations.

## 5. Minimal persisted session state

- [x] 5.1 Write failing SVC_CORE_0005 tests for append-only revision saves,
  restoration after a new store instance, and same-revision idempotence.
- [x] 5.2 Implement SQLite snapshot persistence behind a domain-independent
  store interface.
- [x] 5.3 Verify that prior accepted decisions remain available after later
  session revisions.

## 6. Common result format and demonstration

- [x] 6.1 Write failing SVC_CORE_0006 tests for the common A-D result fields
  and validation errors.
- [x] 6.2 Implement common result validation and a no-LLM demonstration
  function for the control scenario.
- [x] 6.3 Add focused documentation only where the public API or local run
  command is otherwise undiscoverable; do not add control-point status to
  product documentation.

## 7. Verification and delivery

- [x] 7.1 Run focused tests, the full pytest suite, type checks, lint,
  packaging, OpenSpec, and reqstool checks in the locked environment.
- [x] 7.2 Review the diff for scope, security, dependency, and traceability
  regressions.
- [x] 7.3 Record checks, residual risks, and autonomous decisions in the
  external KT-2 decision log.
- [x] 7.4 Keep commit boundaries understandable and grouped by change intent;
  document unavoidable mixed boundaries in the external decision log.
