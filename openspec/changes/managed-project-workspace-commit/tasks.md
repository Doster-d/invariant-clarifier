# Tasks

## 1. Workspace artifact adapter

- [x] 1.1 Add an opt-in workspace repository while preserving the SQLite default.
- [x] 1.2 Write deterministic immutable projections and a current revision pointer.
- [x] 1.3 Reject dirty managed paths and unscoped workspace changes.
- [x] 1.4 Create one local Git commit with commit metadata and no push path.

## 2. Service and client contract

- [x] 2.1 Expose commit id and changed paths in artifact responses.
- [x] 2.2 Add project-root configuration to the service entry points.
- [x] 2.3 Restore workspace commit metadata after service restart.

## 3. Verification

- [x] 3.1 Test clean commits, idempotent revisions, stale conflicts, and dirty paths.
- [x] 3.2 Run focused service, CLI, formatter, and type checks.
- [x] 3.3 Run the workspace acceptance flow and register its actual MVR.
- [x] 3.4 Recover from a managed or session snapshot failure after the Git commit ID is durable.
- [x] 3.5 Link managed revision code to CORE_APP_0003.3 and recovery tests to SVC_CORE_APP_0003.3b.
- [x] 3.6 Migrate the storage adapters to SQLAlchemy Core and verify old database compatibility.
- [x] 3.7 Check that a clean retry remains possible after rejecting dirty managed paths.
- [x] 3.8 Recover an exact retry from the original Git reflog entry after the SQLite binding write fails.
- [x] 3.9 Reject recovery without an original commit witness or after the commit is replaced.
- [x] 3.10 Refuse to republish an existing intent after rewind and reflog loss.
- [x] 3.11 Verify that failures before durable publication permit an exact clean retry.
