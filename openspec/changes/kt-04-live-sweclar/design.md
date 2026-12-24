# Design

## Context

The current CLI and TUI are hard-wired to the duplicate-removal demo. The deterministic core already
owns candidate evaluation, decisions, revisions, and SQLite persistence. The task-bundle validator
already builds strict agent, developer, and evaluator projections.

The live slice must add a task-aware boundary without changing core semantics. Harbor remains an
external task/verifier boundary. The current Harbor 0.30.0 evidence does not prove strict artifact
transfer or Docker `NetworkMode=none`.

## Goals / Non-Goals

**Goals:**

- Start one mode-D session from a validated local bundle.
- Call a fixed real provider for S₀, candidates, proposal conversion, and follow-up observations.
- Store participant text, provider usage metadata, task identity, and deterministic session
  revisions.
- Resume the session without the demo fallback.
- Keep the developer card and evaluator materials outside the provider prompt.

**Non-Goals:**

- A–C execution, generated pytest evaluation, independent gold evaluation, G1/G2, or main-series
  runs.
- Any change to P/F/U/NA/ERROR semantics or the core candidate-selection algorithm.
- Automatic answers for the participant.
- Formal promotion of SWE-Clar to pilot or main-series selection.

## Decisions

1. Add a `live` runtime package beside the core. It uses `SessionStore` and existing domain objects.
2. Validate and project bundles by invoking the existing `scripts.experiment_task` CLI. The runtime
   does not import the non-installable `scripts` namespace.
3. Use a standard-library OpenAI-compatible Chat Completions adapter. The provider URL, key, and
   model come from `IC_LLM_BASE_URL`, `IC_LLM_API_KEY`, and `IC_LLM_MODEL`. The key is not
   persisted.
4. Use a task-derived `LiveExperimentSession`. The first completion creates one property,
   candidates, and observations. A definite participant decision can request another observation set
   when at least two active candidates remain.
5. Store participant text in the existing decision `basis` field with source `participant`. A
   proposal requires an explicit provider conversion of the participant's text into a candidate
   before the core records it.
6. Add a direct Textual surface and an explicit `experiment` CLI command. The existing demo `tui`
   command remains unchanged.
7. Keep SWECLAR-053 as `method-check` with `preparation.status: draft`. Official control logs and
   hidden materials remain outside Git.

## Risks / Trade-offs

- Provider configuration is absent in the current environment. No live human session can be accepted
  until the owner configures it out of band.
- The follow-up provider call is a bounded D prototype, not the full adaptive interview algorithm.
- Harbor 0.30.0 still automatically transfers `/logs/artifacts/` and uses sidecar network control.
  The preparation probe is public-only and does not clear the private-execution blocker.
- The SWE-Clar evaluator registry is reconstructed from published task material. Independent
  researcher approval remains required.
