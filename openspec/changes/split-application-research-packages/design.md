# Design

## Context

The root project currently builds `invariant_clarification` with Hatchling and a single uv lock
file. Research task validation is now under
`experiments/src/invariant_clarification_experiments/task`, and the generic application live runtime
is under `src/invariant_clarification/live`. Research orchestration owns bundle projections, task
metadata, mode and strategy metadata, and the `ic-experiment` command.

The repository must keep application behavior usable without research code. Existing live SQLite
snapshots and deterministic core semantics remain compatibility constraints. Historical KT-03 and
KT-04 change artifacts remain unchanged.

## Goals / Non-Goals

**Goals:**

- Define a root uv workspace with separate Hatchling projects.
- Keep application imports and artifacts independent from the research namespace.
- Expose a small application live interface that accepts a generic clarification context.
- Delegate research orchestration to the application runtime without duplicating clarification
  logic.
- Preserve task-derived metadata and restore behavior for legacy live snapshots.
- Verify separate wheel and sdist boundaries, clean installation, and research test execution.

**Non-Goals:**

- No change to deterministic candidate evaluation, clarification answers, or oracle result
  semantics.
- No implementation of A-C experiment modes, generated-test evaluation, G1/G2, Harbor security
  closure, or scientific approval.
- No migration of closed artifacts into Git.
- No changes to the signed PPP, research protocol, or historical KT-03/KT-04 OpenSpec artifacts.

## Decisions

1. Keep `src/invariant_clarification` as the application package and add
   `experiments/src/invariant_clarification_experiments` as a workspace member.
2. Remove research-only wheel inclusion and the root `experiment` command. The research distribution
   owns `ic-experiment task` and `ic-experiment run`.
3. Keep provider adapters and generic live clarification state in the application. The application
   stores only a context identifier and digest; callers supply prompt context on resume.
4. Keep task validation, role projections, Harbor adapters, task metadata, and mode/strategy
   metadata in the research package. The research wrapper delegates provider prompting, decisions,
   persistence, and core state transitions to the application runtime.
5. Use ordinary package dependency metadata for the research distribution and a workspace source
   only for local lock resolution. The built research artifact still declares a normal application
   dependency.
6. Configure explicit Hatchling wheel and sdist file selection for both projects. The application
   artifacts exclude research source, fixtures, and Harbor adapters.
7. Run application tests from `tests/` and research tests from `experiments/tests` with separate
   package-aware commands. CI runs both suites and inspects both distributions.
8. Record the command migration in current documentation and this change. Do not rewrite historical
   change designs.

## Migration

- `invariant-clarifier experiment ...` becomes `ic-experiment run ...`.
- `python -m scripts.experiment_task ...` becomes `ic-experiment task ...`.
- Harbor adapters move under the research namespace; the synthetic smoke script remains a research
  source command and imports the installed research namespace.
- Existing live databases retain research metadata fields. New runtime metadata adds only a context
  reference and digest. Resume rejects an unavailable or mismatched context instead of creating a
  fallback session.

## Risks / Trade-offs

- The workspace uses editable resolution during development, so independent wheel and sdist
  installation checks are required.
- Legacy snapshots do not contain a generic context reference. The research wrapper reconstructs
  context from validated projections and rejects changed bundle or projection digests.
- The synthetic Harbor smoke remains subject to Harbor 0.30.0 transfer and network limitations. This
  refactor does not claim strict isolation.
- The application public seam is intentionally small. Research-specific metadata remains opaque to
  the generic runtime and is not rendered to participants.
