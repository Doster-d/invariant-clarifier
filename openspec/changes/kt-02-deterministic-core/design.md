# Design

## Context

The package currently contains only its initializer and packaging tests.
The KT-01 contract defines one-operation JSON-compatible observations, three
CEL expressions for applicability, data sufficiency, and the disputed
property, five outcomes, finite observation selection, clarification
responses, separate rule approval, and minimal state restoration.

The repository runs Python 3.12 with uv. The architecture names CEL, SQLite,
and reqstool annotations, but none of the runtime packages is currently
declared. The existing user change in `docs/internal` remains outside this
work.

## Goals / Non-Goals

**Goals:**

- Expose a small typed Python API for the complete KT-2 core slice.
- Keep technical evaluation errors separate from semantic outcomes.
- Make selection and tie-breaking deterministic for the same ordered inputs.
- Preserve old session revisions while allowing restoration of the latest
  revision.
- Produce reqstool annotations on implementation and test functions.
- Keep the public API independent of SQLite table names and dependency-specific
  CEL objects.

**Non-Goals:**

- LLM, MCP, TUI, OMP, SpecMgr, Reqstool service calls, and external project
  access.
- General Python execution, arbitrary CEL extensions, shrinking, or automatic
  observation generation.
- Full specification revision graphs, impact analysis, G1/G2 integration, or
  target-project pytest generation.
- Python 3.14 migration or cross-platform native CEL packaging work.

## Decisions

### Approach options

1. Use a third-party CEL runtime directly in the domain API. This gives real
   CEL semantics but couples callers to a native extension.
2. Implement a small expression parser that accepts only the control-scenario
   syntax. This avoids a native dependency but risks silently defining a
   non-CEL language.
3. Hide the CEL runtime behind a narrow evaluator adapter and keep the domain
   models independent. This preserves CEL semantics and limits the dependency
   boundary.

Choose option 3. The first implementation uses
`cel-expr-python==0.1.4` behind an adapter. A compatibility probe confirmed

evaluation of `result == [1, 2, 3]` on Python 3.12. The adapter exposes only
compile and evaluate operations and maps compile or runtime failures to
`ERROR`.

### Domain model

Use frozen dataclasses and enums from the standard library. The model validates
JSON-compatible observations at the boundary. `Property`, `OracleCandidate`,
`Observation`, `Evaluation`, `DistinguishingQuestion`,
`ClarificationDecision`, `ApprovedRule`, and `CommonOracleResult` are
serializable without exposing storage details.

A candidate has independent CEL expressions for applicability, data
sufficiency, and the property predicate. Evaluation runs them in that order.
`false` applicability returns `NA`; false sufficiency returns `U`; a boolean
predicate returns `P` or `F`; invalid types and exceptions return `ERROR` with
diagnostics.

### Selection

Evaluate every active candidate against every ordered observation. A candidate
set is distinguishing only when one observation has at least one `P` and at
least one `F`. Score the observation with
`min(count(P), count(F))`. Select the greatest positive score. Break equal
scores by a stable JSON complexity key and then the original observation
index. `U`, `NA`, and `ERROR` do not contribute to either semantic group.

### Clarification lifecycle

The session stores active, excluded, and selected candidate states. Accept
excludes only candidates with `F`; reject excludes only candidates with `P`;
defer excludes none and keeps the question open; propose adds a new candidate
without approving it. Excluding every active candidate raises a conflict.
Approval is a separate operation that requires non-empty scope, source, and
basis, then appends a new property revision and an approval record.

### Persistence

Use SQLite from the standard library through a private `SessionStore`. Store
complete serialized session snapshots in append-only revision rows keyed by
session ID and revision. Saving an identical snapshot at the same revision is
idempotent and never replaces an existing row. A divergent snapshot at the
same revision raises a persistence conflict. Loading returns the highest stored
revision. The domain session owns revision increments; the store does not expose
names.

### Traceability

Add `reqstool-python-decorators==0.0.9` as a runtime dependency because
annotated implementation functions import the decorators at module load time.
Annotate the direct implementation functions with `@Requirements` and focused
tests with `@SVCs`. Keep the existing reqstool YAML unchanged.

## Risks / Trade-offs

- `cel-expr-python` is a native package. The current Linux CI lane is the
  verified target; other platforms remain an explicit compatibility risk.
- The first increment accepts only JSON-compatible data and a fixed set of
  CEL variables. Broader CEL types require a later contract change.
- Full snapshot rows simplify restoration and audit history but may cost more
  storage than event-only records. The first increment prioritizes correctness
  and inspectability.
- A test can prove the core contract without proving an external agent will
  honor the state. Agent integration remains outside this change.
