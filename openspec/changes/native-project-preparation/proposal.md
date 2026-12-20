# Proposal

## Why

The service currently commits local JSON projections and accepts a caller's
pass flag. Neither proves that the project artifacts and acceptance tests are
ready for implementation.

## What Changes

- Resolve the approved requirement and required cases in the native Reqstool registry.
- Prepare versioned SpecMgr, Reqstool, OpenSpec, CEL, and pytest artifacts in the target project.
- Separate expected behavioral failures on the baseline from technical failures.
- Bind the verified files and native artifact revisions to the local commit and G2.

## Capabilities

### New Capabilities

- `native-project-preparation` - Prepare and verify project artifacts before implementation.

### Modified Capabilities

None. The existing SQLite demo and JSON projection mode remain available.

## Impact

- Native mode requires a trusted local project and explicit authority for the target files.
- The service does not execute generated Python. The external runner records preparation evidence.
- A synthetic duplicate-removal case verifies integration. Experimental inputs stay private.
