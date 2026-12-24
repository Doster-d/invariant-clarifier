# Proposal

## Why

The repository has a deterministic clarification core and a demo-only TUI. It cannot yet load a
prepared SWE-Clar bundle, call a configured provider, or persist participant-driven mode-D
decisions.

This change provides one bounded live method-check path without claiming pilot or main-series
readiness.

## What Changes

- Add an explicit `experiment` CLI command for a validated local bundle.
- Add a real OpenAI-compatible provider boundary with fixed session configuration and usage
  metadata.
- Add task projections, task-derived S₀/candidate creation, follow-up observations, participant text
  decisions, proposals, and SQLite resume.
- Add a Textual participant surface that exposes the developer-card path separately from the agent
  projection.
- Add a protected SWECLAR-053 method-check bundle outside Git and record its official control
  checks.
- Record the SWE-Clar methodology change, current blockers, and the blocked live-run command.

This change does not implement A–C execution, generated pytest evaluation, G1/G2, the main series,
or a protocol approval.

## Capabilities

### New Capabilities

- `live-experiment-session`: Task-derived mode-D sessions with provider calls, participant
  decisions, persistence, and resume.

### Modified Capabilities

- None. The existing deterministic core semantics remain unchanged.
