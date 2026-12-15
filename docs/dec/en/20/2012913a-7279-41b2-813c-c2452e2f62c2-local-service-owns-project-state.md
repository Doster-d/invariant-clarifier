---
classification: null
created: '2026-12-15T07:06:06.419+03:00'
id: 2012913a-7279-41b2-813c-c2452e2f62c2
status: draft
type: dec
updated: '2026-12-15T07:06:06.419+03:00'
version: 1.0.0
---

# Local service owns project state

## Context and Problem Statement

Invariant Clarifier must keep project state and accepted decisions after a client session closes or
the service restarts. A client must not write domain state directly to SQLite.

## Decision Drivers

- Preserve state across independent TUI and OMP sessions.
- Keep domain transitions under one service owner.
- Restore state from local durable storage after service restart.
- Avoid a global project manager in the first architecture.

## Considered Options

- A client-owned SQLite database would couple every client to persistence and allow inconsistent
  transitions.
- A separate global project manager would add a service boundary that is not required for one
  project per service instance.
- A local service with one project per instance keeps ownership and recovery explicit.

## Decision Outcome

Invariant Clarifier uses a local service as the owner of project state. TUI and external OMP
sessions connect through the application MCP interface over Streamable HTTP. The service persists
state in SQLite, accepts multiple client sessions, serializes state-changing operations, and
restores state after restart.

### Consequences

Clients use service operations and do not write SQLite directly. The service must define recovery
and operation boundaries. A global project manager is out of scope.

### Confirmation

Confirm the architecture in the first SAD and verify state restoration during KT-02 implementation.

## Roles and Responsibilities

### Accountable

Project owner and scientific supervisor.

### Responsible

- Invariant service implementation.
- TUI and OMP integration maintainers.

### Support

- SpecMgr, Reqstool, and OpenSpec integration maintainers.

### Consulted

- Project owner and scientific supervisor.

### Informed

- Contributors to the target project.

## Tags

- kt-01
- architecture
- state
- sqlite
- mcp

## Source

Authorized KT-01 architecture notes: architecture-notes (1).md, sections on conceptual architecture
and ownership of artifacts.

## Pros and Cons

### Option 1: Local service per project

Pros: explicit state ownership, durable recovery, limited deployment scope. Cons: one service
instance serves one project.

### Option 2: Client-owned persistence

Pros: fewer service responsibilities. Cons: inconsistent state transitions and duplicated
persistence logic.

## More Information

Detailed contracts remain in the OpenSpec change and the SAD.

## Updates

<!-- Newest entry first -- prepend new entries directly below this comment. -->

### 2026-12-15 00:00:00.000Z - Created

Recorded the KT-01 architecture decision from the authorized project notes.
