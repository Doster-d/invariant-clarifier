# Proposal

## Why

The repository has the KT-01 contract but no executable deterministic core.
The first implementation must prove the contract without LLM, MCP, TUI, or
external project integrations.

## What Changes

- Add typed domain objects for properties, oracle candidates, observations,
  verdicts, questions, decisions, and common oracle results.
- Add deterministic evaluation of the supported CEL predicate subset with
  separate P, F, U, NA, and ERROR outcomes.
- Add deterministic selection of a distinguishing observation from a finite
  evaluated set.
- Add clarification answer handling, separate general-rule approval, and
  conflict detection.
- Add minimal SQLite persistence and restoration for one clarification
  session.
- Add the KT-01 duplicate-removal scenario as executable tests and a no-LLM
  demonstration entry point.
- Add reqstool implementation and verification annotations for
  CORE_0001-CORE_0006 and SVC_CORE_0001-SVC_CORE_0006.
- Add the required runtime dependencies with locked versions and keep the
  current Python 3.12 environment.

## Capabilities

### New Capabilities

- `deterministic-clarification-core` - Typed evaluation,
  distinguishing-observation selection, clarification decisions, rule
  approval, common result validation, and minimal state restoration.

### Modified Capabilities

- None.

## Impact

- Affected code: `src/invariant_clarification/` and focused tests under
  `tests/`.
- Affected dependency files: `pyproject.toml` and `uv.lock`.
- Affected planning files: this OpenSpec change.
- Affected traceability: implementation and test annotations for the existing
  CORE and SVC records.
- No LLM, MCP, TUI, external integration, target-project test generation, or
  production deployment is included.
