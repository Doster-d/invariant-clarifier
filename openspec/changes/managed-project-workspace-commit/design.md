# Design

## Context

The default service persists managed artifact revisions in SQLite. The target
architecture also needs an opt-in project workspace projection and a local Git
commit before G2. The current increment remains SQLite-only when no workspace is
configured.

## Decisions

### Opt-in workspace boundary

`LocalVerificationService` accepts an optional project root. Without it, the
existing SQLite adapter remains the complete persistence path. With it, the
workspace adapter owns only `.invariant-clarification/artifacts`.

### Deterministic projections

Each artifact kind is written as sorted, UTF-8 JSON under an immutable revision
directory. A `current.json` pointer identifies the active revision. The adapter
returns sorted changed paths and the resulting commit id.

### Git safety

The adapter captures `HEAD`, inspects only its managed directory, and rejects
pre-existing managed changes. It uses argument arrays with a fixed `git -C`
working directory. It never uses a shell, stash, reset, remote, or push.

### G2 binding

The workspace commit is part of the artifact response and is required on the
workspace path before the service returns an authorized artifact revision. The
SQLite-only path remains available for the current local demo and tests.

### SQLite access

Use SQLAlchemy Core for the existing SQLite database. Keep table names, primary
keys, and JSON snapshots unchanged. Create only missing tables; do not rewrite
existing rows. A failed artifact write must not advance the session revision.
Verify that a database produced by the previous service opens and can advance.
The MCP boundary returns a fixed error message for unexpected database errors.
SQL logging at INFO masks bound parameters. Do not enable library debug
logging for private sessions: it can include tool inputs or database rows.

### Failure boundary

SQLite and Git cannot share one transaction. The service records the exact
pending operation before Git. It records the verified commit ID before writing
the managed revision and final session snapshot. Until that snapshot is durable,
the service blocks G2. If either later write fails, the same request resumes the
original commit after restart. A different request cannot finalize the operation.

If Git published a commit but its ID did not become durable, the service blocks
G2 and refuses automatic recovery. Workspace hooks must not write unrelated
files or stage unrelated paths. Hooks run under the configured Git policy.

The adapter assumes one active writer and a trusted local Git workspace.
Acceptance checks require an actual Git repository and SQLite database.
The commit and worktree contents provide the oracle for file changes. The
service response provides the oracle for G2 and revision restoration. Failure
injection tests check two separate SQLite writes after a bound Git commit.
Manual acceptance checks the opt-in CLI and compares MCP results with Git.

## Non-Goals

- SpecMgr MCP client implementation.
- Reqstool MCP client implementation.
- OpenSpec file mutation outside the service-owned projection directory.
- Automatic push or remote repository management.
- Target-program code generation or repair.
