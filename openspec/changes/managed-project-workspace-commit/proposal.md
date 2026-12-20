# Proposal

## Why

The current service stores artifact revisions in SQLite, but it does not update a
project workspace or bind G2 to a local project commit. The architecture target
requires an opt-in workspace path that preserves ownership boundaries and leaves
the default demo path unchanged.

## What Changes

- Add an opt-in workspace artifact adapter for a local Git project.
- Write deterministic immutable projections for managed artifact revisions.
- Reject dirty managed paths and preserve unrelated staged and unstaged changes.
- Create one local commit for a successful managed revision.
- Return the commit identifier and changed paths through artifact responses.
- Keep G2 blocked until the workspace commit is bound to the SQLite snapshot.
- Recover a pending commit by retrying the same operation.
- Keep SQLite-only persistence as the default adapter.

## Capabilities

### New Capabilities

- `managed-project-workspace-commit` - Project projections and local commit binding.

### Modified Capabilities

- `requirement-verification-flow` - Bind prepared G2 artifacts to a project revision.
- `local-service-and-tui` - Expose workspace configuration and commit metadata.

## Impact

- Affected code: artifact repository, service configuration, CLI, and response models.
- The adapter updates only its service-owned projection directory.
- The adapter never runs `push`, changes remotes, or stages unrelated files.
- Existing SQLite tests and the default local demo remain unchanged.
- This change verifies local projections and Git commit binding only. Native
  SpecMgr, Reqstool, OpenSpec, CEL, and pytest artifacts are out of scope.
