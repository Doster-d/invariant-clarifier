# Tasks

## 1. Domain models and boundaries

- [x] 1.1 Add immutable models for properties, candidates, observations,
  evaluations, questions, decisions, approvals, and common results.
- [x] 1.2 Validate JSON values and preserve structured diagnostics.
- [x] 1.3 Add serialization and restoration for all core records.

## 2. Oracle evaluation

- [x] 2.1 Evaluate applicability, data sufficiency, and property CEL in order.
- [x] 2.2 Return P, F, U, NA, and ERROR with technical diagnostics.
- [x] 2.3 Keep the domain API independent of CEL runtime objects.

## 3. Interpretation comparison

- [x] 3.1 Evaluate active candidates over a finite observation set.
- [x] 3.2 Select the maximum positive P/F distinction deterministically.
- [x] 3.3 Exclude U, NA, and ERROR from semantic opposition.

## 4. Clarification lifecycle and approval

- [x] 4.1 Apply accept, reject, defer, and propose decisions.
- [x] 4.2 Preserve source, basis, excluded candidates, and open-question state.
- [x] 4.3 Reject decisions that exclude every active candidate.
- [x] 4.4 Approve a general rule as a separate property revision.

## 5. Persistence and common results

- [x] 5.1 Persist snapshots and restore the latest revision.
- [x] 5.2 Keep identical saves idempotent and reject divergent conflicts.
- [x] 5.3 Preserve decisions, sources, approvals, and candidates after restore.
- [x] 5.4 Validate the common result format for modes A through D.

## 6. Traceability and verification

- [x] 6.1 Add Reqstool annotations for CORE_0001 through CORE_0006 and SVCs.
- [x] 6.2 Split unit and integration verification and add property checks.
- [x] 6.3 Enforce branch coverage of at least 90% in the project gate.
- [x] 6.4 Review immutable boundaries, aliases, conflicts, and serialization.
- [x] 6.5 Record residual risks and autonomous decisions outside the repository.

## 7. KT-02 acceptance checks

- [x] 7.1 Reject candidates from a different property or revision at each boundary.
- [x] 7.2 Retain the original decision context and reuse definite answers after restart.
- [x] 7.3 Read exact saved revisions, including zero, without replacing history.
- [x] 7.4 Exercise the control scenarios C-01 through C-08 and C-10 without an LLM.
