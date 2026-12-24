# Live SWE-Clar D Session Implementation Plan

**Goal:** Add one participant-driven mode-D path that loads a prepared SWE-Clar bundle, calls a
configured real provider for S₀ and candidates, records human text decisions, and resumes durable
state.

**Architecture:** Keep `ClarificationSession` and its P/F/U/NA/ERROR semantics unchanged. Add a
task-aware runtime beside the demo service. The runtime validates and projects the bundle through
the existing experiment-task validator, sends only the agent projection to an OpenAI-compatible
provider, and stores the core session snapshot plus task metadata in one SQLite-backed record. The
existing Textual/MCP stack remains the user interface; Harbor remains the external task/verifier
boundary.

**Tech Stack:** Python 3.12+, stdlib `urllib`, existing Pydantic/SQLAlchemy/SQLite/Textual/FastMCP
code, existing experiment-task validator, pytest.

**Spec:** `docs/research/experiment-protocol.md`, `docs/research/experiment-task-format.md`, and
this bounded slice. The new method-change decision remains separate from signed PPP/EPP.

## Global Constraints

- Preserve the deterministic core and `P/F/U/NA/ERROR` semantics.
- Reject missing provider configuration. Never fall back to demo, mock, or automatic human answers.
- Keep `SWECLAR-086` as historical method-check only. Use a newly prepared Python SWE-Clar bundle
  for live acceptance.
- Keep evaluator materials and the developer card out of the LLM projection.
- Keep Harbor network and artifact-transfer failures explicit. Do not mark KT-03 accepted.
- Do not implement generated pytest/evaluation, A–C execution, G1/G2, or the main series in this
  slice.

## Review Focus

- Missing provider configuration must fail before session creation. Test an absent key/base
  URL/model.
- A valid provider response with malformed JSON or missing candidates must fail without persisting a
  session. Test both cases.
- Bundle projection must contain only the existing agent allowlist. Test that the prompt excludes
  the card and evaluator paths.
- A human answer must be stored as `basis` and must not be synthesized by the provider. Test text
  persistence and revision advancement.
- A resumed session must load the same task and core snapshot without creating the duplicate-removal
  demo. Test close/reopen with SQLite.

### Task 1: Provider Boundary

**Files:**

- Create: `src/invariant_clarification/live/provider.py`
- Test: `tests/unit/test_live_provider.py`

**Interfaces:**

- `OpenAICompatibleProvider.from_environment() -> OpenAICompatibleProvider`
- `OpenAICompatibleProvider.complete_json(system: str, user: str) -> Completion`
- Missing settings raise `ProviderConfigurationError`; transport and malformed responses raise
  `ProviderError`.
- [ ] Write failing tests for missing settings, request shape, usage capture, and malformed
      response.
- [ ] Run the focused provider tests and observe failure.
- [ ] Implement the provider with `urllib.request`, bearer authentication, `messages`,
      `response_format`, and usage parsing.
- [ ] Run the focused provider tests and observe pass.

### Task 2: Prepared Task Runtime and Durable Session

**Files:**

- Create: `src/invariant_clarification/live/task.py`
- Create: `src/invariant_clarification/live/session.py`
- Create: `src/invariant_clarification/live/__init__.py`
- Test: `tests/unit/test_live_session.py`

**Interfaces:**

- `prepare_task(bundle_root: Path, session_root: Path) -> PreparedTask`
- `LiveExperimentSession.start(task: PreparedTask, provider: StructuredProvider,`
  `database: Path, ...) -> LiveState`
- `LiveExperimentSession.answer(answer: ClarificationAnswer, text: str, ...)`
  `-> LiveState`
- `LiveExperimentSession.resume(database: Path, session_id: str) -> LiveState`
- [ ] Write failing tests for explicit task selection, provider-unavailable rejection, two persisted
      human decisions, and resume.
- [ ] Run the focused tests and observe failure.
- [ ] Implement bundle validation/projection, provider-generated task seed parsing, core-session
      creation, human text recording, and SQLite persistence.
- [ ] Run the focused tests and observe pass.

### Task 3: Existing MCP/TUI Entry Surface

**Files:**

- Modify: `src/invariant_clarification/cli.py`
- Create: `src/invariant_clarification/live/client.py`
- Create: `src/invariant_clarification/live/app.py`
- Test: `tests/integration/test_live_cli.py`
- Test: `tests/integration/test_live_tui.py`

**Interfaces:**

- Add an explicit `experiment` command. It accepts a bundle path, database path, provider model
  settings, and mode `D`.
- The live TUI renders task context, the developer-card location, current question, and a text
  input. It never derives an answer or proposal automatically.
- [ ] Write failing integration tests for the explicit command and human text submission.
- [ ] Run the focused tests and observe failure.
- [ ] Implement MCP/TUI adapters over the live session runtime without changing demo behavior.
- [ ] Run the focused integration tests and observe pass.

### Task 4: SWE-Clar 053 Preparation and Readiness Records

**Files:**

- Create outside Git: protected SWE-Clar 053 bundle and preparation logs.
- Create: `docs/research/kt-04-live-sweclar.md`
- Create: `RUN-LIVE.md`
- Modify: `docs/research/README.md`
- [ ] Build the bundle from pinned SWE-Clar commit `6de08a3cf1a2c1e0e8ee4effe75346a92ebef712` using
      only allowed starter materials in the agent projection.
- [ ] Run official acceptance checks on reference/equivalent and verify the incorrect control
      against at least one planned RU. Preserve raw exit codes and logs outside Git.
- [ ] Record the method-change proposal, scope limits, provider blocker, Harbor blockers, and exact
      human-run command.
- [ ] Do not state that live acceptance or KT-03/04/05 is complete.

## Join Verification

- Focused unit and integration tests for the new runtime.
- Existing core scenario tests and repository checks.
- Native Harbor smoke plus negative transfer/network checks. A failed Harbor boundary remains a
  blocker.
- Independent Python/security/code review before any completion claim.
