# Proposal

## Why

The application distribution currently contains research-only task, Harbor, and live experiment
code. This prevents installing Invariant Clarifier without benchmark tooling and makes the
dependency direction between product and research unclear.

## What Changes

- Add a uv workspace member named `invariant-clarification-experiments`.
- Keep the root `invariant-clarification` distribution focused on application behavior and the
  `serve` and `tui` commands.
- Move task-bundle, Harbor, and participant-driven experiment orchestration into the research
  distribution with the `ic-experiment` command.
- Expose a task-independent live clarification runtime from the application package.
- Preserve live SQLite snapshots, provider identity, usage metadata, task digests, and research mode
  metadata through the migration.
- Build and inspect separate wheels and sdists for both distributions.
- Update tests, CI, documentation, and command migration instructions.
- Do not change deterministic core semantics, P/F/U/NA/ERROR semantics, research protocol, task
  selection, or incomplete KT-03/KT-04/KT-05 gates.

## Capabilities

### New Capabilities

- `package-boundaries`: independently installable application and research distributions with an
  explicit dependency direction and artifact boundary.

### Modified Capabilities

- None. The existing deterministic clarification and verification behavior remains unchanged.
