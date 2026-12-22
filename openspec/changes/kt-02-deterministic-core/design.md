# Design

## Context

The core is the deterministic domain boundary for later service and client
features. It accepts one-operation JSON observations, evaluates CEL expressions,
compares interpretations, records clarification decisions, approves a rule
revision, and restores state from SQLite snapshots.

## Goals / Non-Goals

**Goals:**

- Keep models independent from CEL objects and SQLite table names.
- Return typed semantic verdicts and technical diagnostics.
- Make comparison deterministic for the same ordered inputs.
- Preserve decisions, sources, approvals, and revisions through restoration.
- Provide a stable result format and traceability annotations.

**Non-Goals:**

- Local service lifecycle or MCP transport.
- Textual UI or external OMP integration.
- Requirement-to-property or ATDD wrapper generation.
- Artifact updates and completeness gates.
- Arbitrary Python execution or unrestricted CEL extensions.

## Decisions

### CEL boundary

Keep the CEL runtime behind a narrow evaluator adapter. The domain model does
not expose dependency-specific CEL objects. Compilation and runtime failures
become ERROR diagnostics.

### Domain model

Use immutable typed records for properties, candidates, observations,
evaluations, questions, decisions, approvals, and common results. Validate JSON
values at the boundary and return mutable copies only for serialization.
Bind new candidates to the session's single property. Reject a different
property ID or revision before selection, on proposal, and on restore.
Applicability is an executable condition, not a comparison of scope labels.

### Evaluation order

Evaluate applicability, then data sufficiency, then the candidate predicate.
False applicability produces NA. False sufficiency produces U. A boolean
predicate produces P or F. Invalid results and technical failures produce ERROR.
The CEL adapter caches checked expressions, not verdicts. Each evaluation creates
an independent activation. The cache keeps at most 256 programs for the fixed
environment.

### Interpretation comparison

Evaluate each active candidate on every supplied observation. Score an
observation by `min(count(P), count(F))`. Choose the greatest positive score.
Break ties with a stable JSON complexity key and original input order. U, NA,
and ERROR do not form semantic opposition.

### Clarification lifecycle

Accept excludes F candidates. Reject excludes P candidates. Defer keeps the
question open. Propose adds a candidate without approving it. Excluding every
active candidate raises a conflict. Rule approval remains separate.
Keep the original property on each answer, including deferrals. Approval may
change its scope and advances its revision by one. It does not reassign the
candidates or answers. A proposed interpretation must respect earlier definite
answers in the same context. A proposal alone does not accept an observation.
Retain an incompatible proposal as excluded and identify the first conflicting
question. A conflict with no active candidates is not a zero-score search.

### Persistence

Use append-only SQLite snapshots keyed by session ID and revision. Identical
same-revision snapshots are idempotent. Divergent snapshots raise a conflict.
The domain session owns revision changes.
Omitting the revision reads the latest snapshot. An exact lookup never falls
back to another version. Preserve absent legacy fields on round trips; do not
reconstruct past scopes from an approval.
A later snapshot must preserve the recorded questions, answers and approvals.
Reading a historical revision does not authorize replacing newer decisions.

Restoration checks known stage flags, P/F scores and history links before any
state transition. When the latest evaluation batch exists, the selected
question must match that batch. A legacy snapshot can omit that evidence.
Restoration does not recalculate recorded CEL verdicts and does not infer a
missing decision context. It checks consistency within the loaded revision,
not authenticity. It does not compare the loaded row with older revisions.
A writer that controls the entire row remains inside the storage trust boundary.
Native workspace publication verifies its separate evidence before applying changes.

### Evidence boundary

Research evidence about distinguishing examples, testability, human-in-the-loop
oracles, and oracle evaluation is used only within the limits recorded in the
project evidence matrix. It does not prove correctness for arbitrary agent
work.

## Risks / Trade-offs

- The core supports JSON observations and a bounded CEL subset only.
- Artifact and readiness semantics require later application features.
- SQLite snapshots favor restoration and inspection over compact event storage.
- Native CEL portability remains a separate compatibility risk.
