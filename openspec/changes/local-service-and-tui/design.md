# Design

## Context

The architecture defines one local service as the owner of project state. TUI
and OMP sessions connect through one MCP application interface over Streamable
HTTP. The core has a private SQLite adapter but no service boundary, transport,
or interactive client.

## Goals / Non-Goals

**Goals:**

- Keep state ownership in one local service.
- Expose the same operations to TUI and OMP through one API.
- Make the duplicate-removal flow inspectable and repeatable.
- Restore state after reconnect and service restart.
- Show failures for invalid transitions, readiness blocks, and conflicts.

**Non-Goals:**

- Direct SQLite access from clients.
- A global project manager or multi-project server.
- LLM, G1/G2 automation, or production deployment.
- A product-wide TUI. This change provides the first usable flow.

## Decisions

### Service boundary

The service owns loading, transitions, revision checks, and persistence calls. It
returns serializable application records. The SQLite adapter remains private.

### MCP application API

Expose operations for project open, state read, clarification actions, approval,
readiness, and artifact results. Transport details remain outside the domain.

### Streamable HTTP lifecycle

The service starts independently from a client. Disconnect does not delete state.
Reconnect loads the latest revision. Restart reconstructs state from SQLite.
The shipped loopback server starts without an update lookup. The built-in
loopback client connects directly. Remote destinations retain the client
environment's proxy policy.

### Textual client

The TUI renders candidates, observations, verdicts, questions, decisions,
readiness, errors, and artifact results. It calls the API and does not import
persistence.

### Manual acceptance

The acceptance protocol is a real user operation. It creates MVRs only after the
user completes the flow. No synthetic manual result is added before that run.

### Research evidence boundaries

TerzoN is reference evidence for showing multiple oracle outputs and diagnostics.
Its UI and empirical results are not project results. CONTRA's question
qualification is a design input, not a reproduced protocol.

## Risks / Trade-offs

- A transport contract adds compatibility work before the full service exists.
- The first TUI exposes only the duplicate-removal flow.
- Process startup and Streamable HTTP need runtime checks.
- Manual verification remains incomplete until a user records MVRs.
