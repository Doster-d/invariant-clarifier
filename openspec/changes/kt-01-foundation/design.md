# Design

## Context

The repository currently contains a Python package skeleton, quality gates, research documents, an
SRS, an individual plan, OpenSpec configuration, and empty reqstool registries. The authorized KT-01
architecture notes define the target architecture and the first increment. The current Python
project remains configured for Python 3.12; the architecture decision for Python 3.14 is a target
for a later compatibility change, not evidence that the environment has already been migrated.

The repository has a user-owned change in the `docs/internal` submodule. This change must remain
outside the KT-01 commits.

## Goals / Non-Goals

**Goals:**

- Create a traceable KT-01 change through OpenSpec, reqstool, and SpecMgr.
- Define the first deterministic core boundary without committing to Python class names or SQLite
  table names.
- Preserve the distinction between normative requirements, architecture decisions, current
  repository facts, and planned implementation.
- Publish only a safe documentation staging tree that excludes the existing `docs/internal`
  submodule and unrelated LaTeX/PDF materials.
- Prepare issue responses that report evidence and unresolved checks without claiming completion
  prematurely.

**Non-Goals:**

- Implement the deterministic core before KT-02.
- Add MCP, TUI, LLM, OMP, Docker, or external CLI integrations in this change.
- Migrate the project to Python 3.14 without a compatibility probe.
- Publish to GitHub Pages or modify GitHub Issues and remotes.
- Create a second requirements source outside reqstool.

## Decisions

### Requirements and verification ownership

Reqstool system YAML is the source of truth for the six KT-01 core requirements and their six SVCs.
OpenSpec specs reference only reqstool IDs and fixed placeholder scenarios. The future Python
implementation will add `@Requirements` and `@SVCs` decorators at function and test-function level.

SpecMgr stores the architecture decision and project-level decision context. It does not duplicate
the reqstool requirement text. OpenSpec stores the change proposal, behavior references, design, and
implementation tasks.

### First-increment boundary

The first increment covers one disputed property, JSON-compatible observations for one operation,
candidate evaluation, distinguishing-observation selection over a finite evaluated set,
clarification responses, separate general-rule approval, and minimal state persistence. State
transitions and linked operations remain later extensions.

### Service boundary

Invariant is a local service that owns domain state. TUI and external OMP sessions connect through
the application MCP interface over Streamable HTTP. SQLite is private persistence behind the
service. One instance serves one project, accepts multiple client sessions, serializes
state-changing operations, and restores state after restart.

### Oracle contract

Candidates carry a natural-language interpretation, property revision, scope, required observation
data, and CEL expression. The result model distinguishes `P`, `F`, `U`, `NA`, and `ERROR`.
Applicability and data sufficiency are separate from the disputed property. The selection score is
`min(|H_P|, |H_F|)` over the finite evaluated set, with a deterministic simplicity tie-break.

### SRS and plan update

The current SRS is updated only where the authorized KT-01 notes define a target change:
re-connection to an Invariant-initialized project, agent action on behalf of the user with source
and basis retained, and removal of the separate trusted-human confirmation requirement. The update
must preserve experimental human participation in C/D, execution isolation, resource limits, and
G1/G2 readiness checks.

### Product documentation staging

The public documentation site uses `docs-site/` as its `docs_dir`, not the repository-wide `docs/`
directory. This prevents accidental publication of `docs/internal`, PDFs, LaTeX sources, and private
or unrelated research materials. The first site is an architecture and developer baseline. GitHub
Pages publication remains a later infrastructure task.

## Risks / Trade-offs

- Reqstool requirements will report incomplete until code annotations and tests exist. This is
  expected evidence for a pre-implementation KT-01 baseline.
- The current `reqstool` CLI does not expose the `generate-json` command described by the local
  plugin reference. Use the available CLI validation/status commands and reqstool MCP status
  instead.
- The target Python 3.14 stack is not yet compatible evidence. Keep the current environment until
  KT-02 probes the dependency set.
- Architecture notes authorize target decisions, but implementation and acceptance remain
  unverified. Issue replies must label these states separately.
- A separate documentation tree avoids accidental publication but requires a later explicit build
  and Pages workflow.
