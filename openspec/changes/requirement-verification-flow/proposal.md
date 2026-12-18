# Proposal

## Why

The repository proves a deterministic core, but it does not turn an accepted
requirement into a complete executable verification set. The next feature must
connect interpretation, oracle generation, ATDD checks, observation execution,
readiness gates, revisions, and related artifacts.

## What Changes

- Generate a property model with applicability, sufficiency, and CEL expressions.
- Generate traceable ATDD wrappers linked to Reqstool requirements and SVCs.
- Execute wrappers on return, expected-exception, and observation-error cases.
- Compare interpretations and select deterministic distinguishing observations.
- Block implementation when the set is incomplete or technically invalid.
- Create G2 authorization bound to scope, requirement revisions, basis, and checks.
- Persist revisions and update related project artifacts.

### New Capabilities

- `requirement-verification-flow` - Generate, execute, compare, gate, persist,
  and revise requirement verification artifacts.

### Modified Capabilities

- `deterministic-clarification-core` - Reuse the existing deterministic core.

## Impact

- Affected code: domain, oracle, session, persistence, and service layers.
- Affected artifacts: CORE_APP_0001 through CORE_APP_0003 and their SVCs.
- No Textual UI is included. Client access belongs to `local-service-and-tui`.
