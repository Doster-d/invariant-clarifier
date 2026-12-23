"""Exercise terminal rendering, decisions, approval, and reconnect."""

# flake8: noqa: WPS110, WPS118, WPS202, WPS226, WPS234
import asyncio
import sqlite3
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, closing
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Literal

import pytest
from fastmcp import Client
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.tools import ToolResult
from fastmcp.utilities.tests import asgi_client
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.integration.mcp_fixtures import approve_over_client, prepared_check
from tests.integration.session_history_fixtures import store_legacy_conflict
from tests.integration.workspace_fixtures import (
    POINTER_PATH,
    Workspace,
    reject_sqlite_write,
)
from tests.terminal_actions import click_button
from textual.widgets import Button

from invariant_clarification import demo
from invariant_clarification.domain.enums import ClarificationAnswer
from invariant_clarification.service import LocalVerificationService, create_mcp_server
from invariant_clarification.service.models import ApprovedRuleResponse, StateResponse
from invariant_clarification.tui import (
    DuplicateRemovalApp,
    McpVerificationClient,
)


@asynccontextmanager
async def _connect(
    service: LocalVerificationService,
    transport: Literal['memory', 'streamable-http'] = 'memory',
) -> AsyncGenerator[McpVerificationClient]:
    server = create_mcp_server(service)
    connection = (
        Client(server)
        if transport == 'memory'
        else asgi_client(server, transport='streamable-http')
    )
    async with connection as mcp_client:
        yield McpVerificationClient.from_fastmcp_client(mcp_client)


def _assert_opening_panels(app: DuplicateRemovalApp) -> None:
    candidates = str(app.query_one('#candidates').render())
    assert 'C1: Keep one copy of each value [active]' in candidates
    assert 'C2: Remove every repeated value [active]' in candidates
    assert str(app.query_one('#question').render()) == (
        "Question: {'input': [1, 2, 2, 3], 'result': [1, 3]}\nVerdicts: C1=F, C2=P"
    )


@SVCs(
    'invariant-clarification:SVC_CORE_APP_0004',
    'invariant-clarification:SVC_CORE_APP_0004.3a',
)
@pytest.mark.parametrize('transport', ['memory', 'streamable-http'])
def test_textual_client_renders_and_applies_answer(
    tmp_path: Path,
    transport: Literal['memory', 'streamable-http'],
) -> None:
    """Render the session and record an answer over both CLI transports."""
    service = LocalVerificationService(tmp_path / 'service.sqlite3')

    async def exercise() -> None:  # noqa: WPS430
        async with _connect(service, transport) as client:
            app = DuplicateRemovalApp(client)
            async with app.run_test() as pilot:
                _assert_opening_panels(app)
                diagnostics = str(app.query_one('#readiness').render())
                assert 'Implementation is not authorized yet.' in diagnostics
                assert 'g2_not_authorized' not in diagnostics
                await click_button(pilot, '#accept')
                assert 'accept' in str(app.query_one('#decisions').render())
                assert str(app.query_one('#question').render()) == 'Question: resolved'

            state = await client.get_state()
            assert state.decisions[0].answer == 'accept'
            assert state.decisions[0].source == 'mcp:unverified:user'

    asyncio.run(exercise())


async def _exercise_keyboard_answers(service: LocalVerificationService) -> None:
    async with _connect(service) as client:
        app = DuplicateRemovalApp(client)
        async with app.run_test() as pilot:
            opened = await client.get_state()
            assert opened.current_question is not None
            unrelated = Button('Unrelated', id='unrelated')
            await app.mount(unrelated)
            unrelated.press()
            await pilot.pause()
            assert await client.get_state() == opened

            await pilot.press('d')
            deferred = await client.get_state()
            assert deferred.current_question == opened.current_question
            assert 'Decisions: defer' in str(app.query_one('#decisions').render())

            await pilot.press('r')
            rejected = await client.get_state()
            assert rejected.current_question is None
            assert rejected.decisions[-1].excluded_candidate_ids == ['C2']
            assert 'Decisions: defer, reject' in str(
                app.query_one('#decisions').render()
            )


@SVCs('invariant-clarification:SVC_CORE_0003')
def test_textual_keyboard_answers_preserve_or_resolve_question(tmp_path: Path) -> None:
    """Ignore unrelated controls, defer the question, then reject it."""
    asyncio.run(
        _exercise_keyboard_answers(LocalVerificationService(tmp_path / 'keys.sqlite3'))
    )


async def _exercise_failed_answer(database: Path) -> None:
    async with _connect(LocalVerificationService(database)) as client:
        app = DuplicateRemovalApp(client)
        async with app.run_test() as pilot:
            opened = await client.get_state()
            with reject_sqlite_write(database, 'INSERT ON session_revisions'):
                await click_button(pilot, '#accept')
            assert 'State database operation failed' in str(
                app.query_one('#errors').render()
            )
            assert 'Decisions: none' in str(app.query_one('#decisions').render())
            assert await client.get_state() == opened

            await pilot.press('a')
            answered = await client.get_state()
            assert [decision.answer for decision in answered.decisions] == ['accept']
            assert 'Error:' not in str(app.query_one('#errors').render())


@SVCs('invariant-clarification:SVC_CORE_APP_0004.1')
def test_textual_rejected_write_leaves_answer_retryable(tmp_path: Path) -> None:
    """Report a failed save without displaying or persisting an unapplied answer."""
    asyncio.run(_exercise_failed_answer(tmp_path / 'failed-answer.sqlite3'))


async def _exercise_proposal_without_active_candidates(database: Path) -> None:
    async with _connect(LocalVerificationService(database)) as client:
        app = DuplicateRemovalApp(client)
        async with app.run_test() as pilot:
            restored = await client.get_state()
            assert restored.current_question is not None
            assert all(
                candidate.status == 'excluded' for candidate in restored.candidates
            )

            await pilot.press('n')
            assert 'Decisions: accept, propose, propose, reject, defer' in str(
                app.query_one('#decisions').render()
            )
            assert 'Error:' not in str(app.query_one('#errors').render())
            assert await client.get_state() == restored


def test_textual_proposal_needs_an_active_candidate(tmp_path: Path) -> None:
    """Do not derive a proposal from excluded candidates after reconnecting."""
    database = tmp_path / 'no-active-candidates.sqlite3'
    store_legacy_conflict(
        database,
        project_id=demo.DEFAULT_PROJECT_ID,
        session_id=demo.DEFAULT_SESSION_ID,
    )
    asyncio.run(_exercise_proposal_without_active_candidates(database))


async def _exercise_literal_failure(service: LocalVerificationService) -> None:
    async with _connect(service) as client:
        approved = await approve_over_client(client)
        check = dict(prepared_check(approved), check_id='test_order[red]', passed=False)
        await client.record_prepared_checks(
            [check], 'change-1', 'basis-1', approved.session_revision
        )
        app = DuplicateRemovalApp(client)
        async with app.run_test():
            panel = str(app.query_one('#readiness').render())
            assert 'Readiness: blocked' in panel
            assert 'Check test_order[red] failed.' in panel


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
def test_failed_check_id_is_literal(tmp_path: Path) -> None:
    """Keep the parameter that distinguishes a failed case from its siblings."""
    asyncio.run(
        _exercise_literal_failure(
            LocalVerificationService(tmp_path / 'failed.sqlite3'),
        )
    )


@pytest.mark.parametrize('legacy', [False, True])
def test_textual_client_reconnects_to_mcp_proposal(
    tmp_path: Path,
    *,
    legacy: bool,
) -> None:
    """Approve the recorded candidate or require selection when provenance is absent."""
    database = tmp_path / 'reconnect.sqlite3'

    async def exercise() -> None:  # noqa: WPS430
        async with _connect(LocalVerificationService(database)) as client:
            opened = await client.open_project()
            proposal = opened.candidates[0].model_dump(mode='json')
            proposal['candidate_id'] = 'C3'
            proposed = await client.apply_answer(
                ClarificationAnswer.PROPOSE, opened.session_revision, proposal
            )
            assert proposed.decisions[-1].proposed_candidate_id == 'C3'

        if legacy:
            with closing(sqlite3.connect(database)) as connection, connection:
                connection.execute(
                    'UPDATE session_revisions SET snapshot = '
                    "json_remove(snapshot, '$.decisions[0].proposed_candidate_id') "
                    'WHERE revision = ?',
                    (proposed.session_revision,),
                )

        async with _connect(LocalVerificationService(database)) as client:
            app = DuplicateRemovalApp(client)
            async with app.run_test() as pilot:
                await click_button(pilot, '#approve')
                if legacy:
                    errors = str(app.query_one('#errors').render())
                    assert 'select a candidate' in errors

            state = await client.get_state()
            if legacy:
                assert state.session_revision == proposed.session_revision
                assert state.property_spec.status == 'open'
            else:
                rule = next(
                    result.artifact
                    for result in state.artifact_results
                    if result.kind == 'approved_rule'
                )
                assert isinstance(rule, ApprovedRuleResponse)
                assert rule.candidate_id == 'C3'

    asyncio.run(exercise())


async def _exercise_answer_recovery(database: Path, refresh_key: str) -> None:
    async with (
        _connect(LocalVerificationService(database)) as client,
        _connect(LocalVerificationService(database)) as writer,
    ):
        app = DuplicateRemovalApp(client)
        async with app.run_test() as pilot:
            opened = await writer.open_project()
            deferred = await writer.apply_answer('defer', opened.session_revision)

            await pilot.press(refresh_key)
            assert 'defer' in str(app.query_one('#decisions').render())
            assert await client.get_state() == deferred
            if refresh_key == 'a':
                assert 'Review the refreshed state' in str(
                    app.query_one('#errors').render()
                )

            await click_button(pilot, '#accept')
            state = await client.get_state()
            assert [decision.answer for decision in state.decisions] == [
                'defer',
                'accept',
            ]


@pytest.mark.parametrize('refresh_key', ['a', 'f5'])
def test_textual_client_reopens_for_stale_answer_or_refresh(
    tmp_path: Path,
    refresh_key: str,
) -> None:
    """Reopen durable state without replaying the rejected answer."""
    asyncio.run(_exercise_answer_recovery(tmp_path / 'revision.sqlite3', refresh_key))


async def _exercise_failed_refresh(
    app: DuplicateRemovalApp, pointer: Path, property_revision: int
) -> None:
    async with app.run_test() as pilot:
        assert 'Readiness: ready (evidence mode: demo)' in str(
            app.query_one('#readiness').render()
        )
        artifacts = str(app.query_one('#artifacts').render())
        assert 'Implementation authorization: authorized (evidence mode: demo,' in (
            artifacts
        )
        assert 'g2_authorization' not in artifacts
        assert f'Approved rule revision: {property_revision}' in artifacts
        original = pointer.read_bytes()
        pointer.write_bytes(b'{}\n')

        await pilot.press('f5')
        failure = str(app.query_one('#errors').render())
        assert 'Error:' in failure
        for panel in (
            'candidates',
            'observations',
            'question',
            'decisions',
            'readiness',
            'artifacts',
        ):
            assert f'{panel.capitalize()}: unavailable' in str(
                app.query_one(f'#{panel}').render()
            )
        for action in ('accept', 'reject', 'defer', 'propose', 'approve'):
            assert app.query_one(f'#{action}', Button).disabled

        await pilot.press('a', 'n', 'p')
        assert str(app.query_one('#errors').render()) == failure

        pointer.write_bytes(original)
        await pilot.press('f5')
        assert 'Readiness: ready' in str(app.query_one('#readiness').render())
        assert 'Implementation authorization: authorized' in str(
            app.query_one('#artifacts').render(),
        )


async def _exercise_workspace_repair(workspace: Workspace) -> None:
    async with _connect(workspace.service()) as client:
        approved = await approve_over_client(client)
        ready = await client.record_prepared_checks(
            [prepared_check(approved)], 'change-1', 'basis-1', approved.session_revision
        )
        assert ready.readiness.ready
        assert ready.session_revision > approved.session_revision
        await _exercise_failed_refresh(
            DuplicateRemovalApp(client),
            workspace.root / POINTER_PATH,
            approved.property_spec.revision,
        )


def test_textual_client_hides_g2_after_failed_workspace_refresh(
    workspace: Workspace,
) -> None:
    """Withdraw stale readiness and allow a fresh reopen after workspace repair."""
    asyncio.run(_exercise_workspace_repair(workspace))


async def _exercise_approval_recovery(database: Path) -> None:
    async with (
        _connect(LocalVerificationService(database)) as client,
        _connect(LocalVerificationService(database)) as writer,
    ):
        app = DuplicateRemovalApp(client)
        async with app.run_test() as pilot:
            await click_button(pilot, '#accept')
            answered = await writer.open_project()
            approved = await writer.approve_rule(
                'C2', answered.session_revision, answered.decisions[-1].question_id
            )

            await click_button(pilot, '#approve')
            assert 'Review the refreshed state' in str(
                app.query_one('#errors').render()
            )
            assert 'Approved rule revision:' in str(
                app.query_one('#artifacts').render()
            )
            assert await client.get_state() == approved


def test_textual_client_reopens_after_stale_mcp_approval(tmp_path: Path) -> None:
    """Report the competing approval instead of replaying the terminal's approval."""
    asyncio.run(_exercise_approval_recovery(tmp_path / 'revision.sqlite3'))


def _assert_duplicate_removal_observations(
    app: DuplicateRemovalApp, state: StateResponse
) -> None:
    observations = str(app.query_one('#observations').render())
    assert (
        "Observation: {'input': [1, 2, 2, 3], 'result': [1, 2, 3]}\n"
        'Verdicts: C1=P, C2=F'
    ) in observations
    assert (
        "Observation: {'input': [1, 2, 2, 3], 'result': [1, 3]}\nVerdicts: C1=F, C2=P"
    ) in observations
    for evaluated in state.evaluated_observations:
        verdicts = ', '.join(
            f'{result.candidate_id}={result.verdict}'
            for result in evaluated.evaluations
        )
        assert f'Observation: {evaluated.observation.root}\nVerdicts: {verdicts}' in (
            observations
        )


async def _approve_proposal(database: Path) -> StateResponse:
    async with _connect(
        LocalVerificationService(database), 'streamable-http'
    ) as client:
        app = DuplicateRemovalApp(client)
        async with app.run_test() as pilot:
            await click_button(pilot, '#propose')
            assert 'Decisions: propose' in str(app.query_one('#decisions').render())
            assert str(app.query_one('#question').render()) == 'Question: resolved'
            proposed = await client.get_state()
            _assert_duplicate_removal_observations(app, proposed)
            proposed_id = proposed.decisions[-1].proposed_candidate_id
            assert proposed_id is not None
            await click_button(pilot, '#approve')
            assert app.query_one('#approve', Button).disabled
            await pilot.press('p')
            assert 'select a candidate' not in str(app.query_one('#errors').render())
            approved = await client.get_state()
            approved_rule = _assert_approved_panels(app, approved)

    assert approved_rule.candidate_id == proposed_id
    assert approved_rule.source == 'mcp:unverified:user'
    assert approved_rule.basis == 'Textual approval'
    return approved


def _assert_approved_panels(
    app: DuplicateRemovalApp, state: StateResponse
) -> ApprovedRuleResponse:
    result = next(
        entry for entry in state.artifact_results if entry.kind == 'approved_rule'
    )
    rule = result.artifact
    assert isinstance(rule, ApprovedRuleResponse)
    selected = f'{rule.candidate_id}: {rule.rule} [selected]'
    assert selected in str(app.query_one('#candidates').render())
    artifacts = str(app.query_one('#artifacts').render())
    assert (
        f'approved_rule: committed (artifact revision {result.revision})' in artifacts
    )
    assert f'Approved rule revision: {state.property_spec.revision}' in artifacts
    assert 'Authorization revision:' not in artifacts
    assert 'Implementation authorization:' not in artifacts
    assert 'Readiness: blocked (evidence mode: demo)' in str(
        app.query_one('#readiness').render()
    )
    assert state.authorization is None
    return rule


async def _exercise_proposal_restart(database: Path) -> None:
    approved = await _approve_proposal(database)
    async with _connect(
        LocalVerificationService(database), 'streamable-http'
    ) as client:
        app = DuplicateRemovalApp(client)
        async with app.run_test():
            assert 'Decisions: propose' in str(app.query_one('#decisions').render())
            assert await client.get_state() == approved
            _assert_approved_panels(app, approved)


@SVCs(
    'invariant-clarification:SVC_CORE_APP_0004.3a',
    'invariant-clarification:SVC_CORE_APP_0005a',
)
def test_textual_client_restores_its_approved_proposal(tmp_path: Path) -> None:
    """Keep the approved proposal and its artifact visible after service restart."""
    asyncio.run(_exercise_proposal_restart(tmp_path / 'approved-proposal.sqlite3'))


async def _exercise_startup_failure(database: Path) -> None:
    server = create_mcp_server(LocalVerificationService(database))
    async with Client(server) as mcp_client:
        client = McpVerificationClient(
            partial(mcp_client.call_tool, raise_on_error=False)
        )

        app = DuplicateRemovalApp(client)
        async with app.run_test():
            error = str(app.query_one('#errors').render())
            assert 'MCP tool open_project failed' in error
            assert 'State database operation failed.' in error


def test_textual_client_renders_operation_errors(tmp_path: Path) -> None:
    """Surface an uncoded MCP startup error without exposing SQLite details."""
    database = tmp_path / 'invalid.sqlite3'
    database.write_bytes(b'not a SQLite database')
    asyncio.run(_exercise_startup_failure(database))


async def _invalid_refresh_reply(
    client: Client,
    structured: dict[str, object] | None,
    name: str,
    arguments: dict[str, object],
) -> object:
    reply = await client.call_tool(name, arguments)
    if name == 'open_project' and arguments:
        return replace(reply, structured_content=structured, data=None)
    return reply


async def _exercise_invalid_refresh(
    database: Path, structured: dict[str, object] | None
) -> None:
    server = create_mcp_server(LocalVerificationService(database))
    async with Client(server) as mcp_client:
        client = McpVerificationClient(
            partial(_invalid_refresh_reply, mcp_client, structured)
        )
        app = DuplicateRemovalApp(client)
        async with app.run_test() as pilot:
            accept = app.query_one('#accept', Button)
            assert not accept.disabled
            assert 'Readiness: blocked' in str(app.query_one('#readiness').render())

            await pilot.press('f5')

            _assert_invalid_reply(app, 'open_project')


def _assert_invalid_reply(app: DuplicateRemovalApp, tool: str) -> None:
    error = str(app.query_one('#errors').render())
    assert f'Error: MCP tool {tool} returned' in error
    assert 'structured data' in error
    assert 'Readiness: unavailable' in str(app.query_one('#readiness').render())
    assert app.query_one('#accept', Button).disabled


@pytest.mark.parametrize('structured', [None, {}], ids=['text-only', 'malformed'])
def test_textual_client_invalidates_state_after_invalid_refresh(
    tmp_path: Path, structured: dict[str, object] | None
) -> None:
    """Report a bad MCP reply and stop offering actions against stale state."""
    asyncio.run(
        _exercise_invalid_refresh(tmp_path / 'invalid-reply.sqlite3', structured)
    )


class _InvalidWireReply(Middleware):
    """Corrupt one tool's response after execution but before wire serialization."""

    def __init__(self, tool: str, structured: dict[str, object] | None) -> None:
        self.tool = tool
        self.structured = structured
        self.active = False
        self.answer_requests = 0

    async def on_call_tool(
        self, context: MiddlewareContext, call_next: CallNext
    ) -> ToolResult:
        if context.message.name == 'apply_answer':
            self.answer_requests += 1
        result = await call_next(context)
        if self.active and context.message.name == self.tool:
            return ToolResult(
                content=result.content, structured_content=self.structured
            )
        return result


async def _exercise_invalid_wire_reply(
    database: Path, key: str, tool: str, structured: dict[str, object] | None
) -> None:
    server = create_mcp_server(LocalVerificationService(database))
    fault = _InvalidWireReply(tool, structured)
    server.add_middleware(fault)
    async with Client(server) as mcp_client:
        app = DuplicateRemovalApp(McpVerificationClient.from_fastmcp_client(mcp_client))
        async with app.run_test() as pilot:
            assert 'Decisions: none' in str(app.query_one('#decisions').render())
            fault.active = True
            await pilot.press(key)
            _assert_invalid_reply(app, tool)
            assert 'Decisions: unavailable' in str(app.query_one('#decisions').render())
            assert fault.answer_requests == (1 if tool == 'apply_answer' else 0)

            fault.active = False
            await pilot.press('f5')
            expected = 'accept' if key == 'a' else 'none'
            assert f'Decisions: {expected}' == str(app.query_one('#decisions').render())


@pytest.mark.parametrize(
    ('key', 'tool', 'structured'),
    [('f5', 'open_project', None), ('a', 'apply_answer', {})],
    ids=['text-only-refresh', 'malformed-mutation'],
)
def test_textual_client_invalidates_state_after_invalid_wire_reply(
    tmp_path: Path, key: str, tool: str, structured: dict[str, object] | None
) -> None:
    """Withdraw state if the SDK rejects a tool's successful response."""
    asyncio.run(
        _exercise_invalid_wire_reply(
            tmp_path / 'wire-reply.sqlite3', key, tool, structured
        )
    )


async def _call_tool_with_bug(
    client: Client,
    failing_tool: str,
    error_type: type[Exception],
    name: str,
    arguments: dict[str, object],
) -> object:
    if name == failing_tool:
        message = (
            f'Invalid structured content returned by tool {name}: '
            'Unexpected error in the local client'
        )
        raise error_type(message)
    return await client.call_tool(name, arguments)


async def _exercise_client_bug(
    database: Path, failing_tool: str, error_type: type[Exception]
) -> None:
    server = create_mcp_server(LocalVerificationService(database))
    async with Client(server) as mcp_client:
        client = McpVerificationClient(
            partial(_call_tool_with_bug, mcp_client, failing_tool, error_type)
        )
        app = DuplicateRemovalApp(client)
        async with app.run_test() as pilot:
            if failing_tool == 'apply_answer':
                await pilot.press('a')


@pytest.mark.parametrize('failing_tool', ['open_project', 'apply_answer'])
@pytest.mark.parametrize('error_type', [ValueError, RuntimeError])
def test_textual_client_does_not_hide_unexpected_errors(
    tmp_path: Path,
    failing_tool: str,
    error_type: type[Exception],
) -> None:
    """Let Textual report client bugs rather than treating them as tool failures."""
    with pytest.raises(error_type, match='Unexpected error in the local client'):
        asyncio.run(
            _exercise_client_bug(
                tmp_path / 'client-bug.sqlite3', failing_tool, error_type
            )
        )
