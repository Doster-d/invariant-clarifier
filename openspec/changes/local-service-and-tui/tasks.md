# Tasks

## 1. Local state-owning service

- [x] 1.1 Define records for project state, questions, decisions, readiness, and artifacts.
- [x] 1.2 Implement service operations around the core and private SQLite adapter.
- [x] 1.3 Enforce revision checks, invalid-transition errors, and no client persistence access.

## 2. MCP application API

- [x] 2.1 Define schemas for project open, state, actions, approval, readiness, and artifacts.
- [x] 2.2 Implement Streamable HTTP transport for the local service.
- [x] 2.3 Test valid calls, structured errors, reconnect, and service restart.

## 3. Textual client

- [x] 3.1 Implement screens for state, candidates, observations, verdicts, questions, and artifacts.
- [x] 3.2 Implement accept, reject, defer, propose, and approve through the API.
- [x] 3.3 Render readiness blocks, conflicts, and artifact results without hiding errors.

## 4. Reconnect and acceptance flow

- [x] 4.1 Add a restartable service entry point and client reconnect path.
- [x] 4.2 Run the duplicate-removal flow and restore approved state after restart.
- [ ] 4.3 Record real MVRs for SVC_CORE_APP_0004.3 and SVC_CORE_APP_0005.

## 5. Verification and handoff

- [x] 5.1 Add Reqstool annotations and SVC coverage for CORE_APP_0004, CORE_APP_0004.1,
  CORE_APP_0004.2, CORE_APP_0004.3, and CORE_APP_0005.
- [x] 5.2 Run structural specification, unit, integration, and runtime checks.
- [ ] 5.3 Publish the manual acceptance protocol without synthetic MVRs.
