# Design

## Context

The repository has typed properties, JSON observations, CEL evaluation, candidate
selection, clarification, SQLite snapshots, and Reqstool annotations. This
feature connects those boundaries to requirement revisions, ATDD wrappers,
readiness decisions, and related artifacts.

## Goals / Non-Goals

**Goals:**

- Define a boundary from accepted requirement to property, CEL, and ATDD wrapper.
- Separate readiness from semantic oracle results.
- Preserve P, F, U, NA, and ERROR and expected-exception observations.
- Trace results to requirement, SVC, source, basis, and revision.
- Update artifacts only after completeness and technical readiness pass.

**Non-Goals:**

- LLM provider integration or model selection.
- Textual UI or MCP transport.
- Arbitrary Python execution or unrestricted CEL extensions.
- Experimental A-D evaluation and hidden benchmark data.

## Decisions

### Reqstool owns normative content

Reqstool requirements and SVCs remain the source of truth. OpenSpec references
only IDs. Generated properties, wrappers, and artifact revisions store the
source IDs and revision they used.

### Readiness is separate from verdicts

P, F, U, NA, and ERROR describe one candidate on one observation. A readiness
result records missing coverage, invalid expressions, missing wrappers, and
technical failures. A set that is not ready cannot advance to implementation.

### Generation is staged

The service accepts a requirement revision and produces a draft property set.
Validation checks expressions, traceability, wrapper availability, and supported
observation shape before the set becomes ready.

### G2 authorization is explicit

Readiness does not authorize implementation by itself. A valid G2 record binds
the OpenSpec Change scope, requirement revisions, decision basis, and prepared
checks. A revision of a bound requirement invalidates that authorization.

### Execution uses a bounded adapter

The existing CEL adapter remains the execution boundary. It receives JSON
observations and normalized expected exceptions. It returns typed verdicts and
diagnostics. The service does not execute generated Python.

### Comparison uses deterministic evidence

The service evaluates active candidates on the finite observation set, computes
the positive P/F distinction, and applies stable tie-breaking. Hypothesis may
provide bounded observations later, but it does not replace the evidence record.

### Artifact updates are revisioned

An approved set records the requirement revision, SVC IDs, source references,
decision basis, and affected artifact revisions. The adapter updates managed
artifacts through a service operation. Direct client writes are out of scope.

### Research evidence boundaries

ARTEMIS supports a balanced distinction score, but not its temporal trace claims.
CONTRA supports qualifying behavioral questions, but not its full protocol.
OASIs separates false positives and false negatives, but readiness is not proof
of oracle correctness. TerzoN supports showing multiple oracle outputs, but its
empirical UI results are not project results. LTLTalk remains reference-only.

The limits are recorded in the Zotero collection and the evidence matrix. Check
the cited section and limitation before adding a research claim.

## Risks / Trade-offs

- A wrapper can be executable but semantically incomplete.
- Artifact updates can fail partially across files.
- The first feature remains limited to JSON and the supported CEL subset.
