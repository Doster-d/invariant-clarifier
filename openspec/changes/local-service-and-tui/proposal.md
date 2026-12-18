# Proposal

## Why

The core is exercised through Python calls and tests, so a person cannot inspect
state or validate reconnect behavior through the product boundary. This feature
makes the flow observable without allowing clients to write SQLite directly.

## What Changes

- Add a local service that owns one project's state and revisions.
- Expose service operations through one MCP API over Streamable HTTP.
- Add a Textual client for candidates, observations, verdicts, questions,
  decisions, readiness, and artifact results.
- Support reconnect and service restart without losing state.
- Provide a manual duplicate-removal acceptance flow covering accept, reject,
  defer, propose, approval, persistence, reconnect, and artifact revision.

## Capabilities

### New Capabilities

- `local-service-and-tui` - State-owning service and unified clients.

### Modified Capabilities

- `requirement-verification-flow` - Expose verification operations to clients.

## Impact

- Affected code: service, MCP transport, and Textual client packages.
- Clients use service operations and never write SQLite directly.
- Manual SVCs CORE_APP_0004.3 and CORE_APP_0005 receive MVRs after a real run.
- No production deployment or multi-project manager is included.
