# Proposal

## Why

The repository needed an executable deterministic clarification core before
application clients could use it. The core provides durable domain behavior
for properties, oracle evaluation, interpretation comparison, clarification,
approval, persistence, and common results.

## What Changes

- Add typed models for properties, candidates, observations, verdicts, questions,
  decisions, approvals, and common oracle results.
- Evaluate the supported CEL subset with P, F, U, NA, and ERROR outcomes.
- Select a distinguishing observation with deterministic tie-breaking.
- Apply accept, reject, defer, and propose decisions with source and basis.
- Approve a general rule as a separate property revision.
- Bind candidates and answers to the property under discussion.
- Restore the latest SQLite snapshot or a specific saved session revision.
- Preserve the common oracle result format for modes A through D.
- Add Reqstool annotations for CORE_0001 through CORE_0006 and their SVCs.

## Capabilities

### New Capabilities

- `deterministic-clarification-core` - Typed evaluation, comparison,
  clarification lifecycle, rule approval, persistence, and result validation.

### Modified Capabilities

- None.

## Impact

- Affected code: `src/invariant_clarification/` and focused tests.
- Affected dependencies: `pyproject.toml` and `uv.lock`.
- Affected traceability: CORE_0001 through CORE_0006 and their SVCs.
- Application service, MCP, Textual client, artifact updates, and LLM work are
  separate feature changes.
