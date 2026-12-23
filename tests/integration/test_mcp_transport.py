"""Verify MCP listener, schema, session binding, and wire responses."""

# flake8: noqa: WPS110, WPS118, WPS202, WPS210, WPS218, WPS226, WPS234
import asyncio
import logging
import sqlite3
from contextlib import closing
from functools import partial
from pathlib import Path
from typing import cast

import pytest
from fastmcp import Client, FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.tools import ToolResult
from fastmcp.utilities.tests import asgi_client
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.integration.mcp_fixtures import prepared_check

from invariant_clarification.domain.enums import CandidateStatus
from invariant_clarification.service import (
    LocalVerificationService,
    StateResponse,
    create_mcp_server,
    run_mcp_server,
)
from invariant_clarification.tui import McpVerificationClient


def test_mcp_server_registers_application_tools(tmp_path: Path) -> None:
    """Register the complete application operation set."""
    server = create_mcp_server(LocalVerificationService(tmp_path / 'service.sqlite3'))
    names = {tool.name for tool in asyncio.run(server.list_tools())}

    assert names == {
        'open_project',
        'get_state',
        'apply_answer',
        'approve_rule',
        'record_prepared_checks',
        'check_readiness',
    }


async def _check_mcp_session_binding(database: Path) -> None:
    server = create_mcp_server(LocalVerificationService(database))
    async with Client(server) as first, Client(server) as second:
        for operation in ('get_state', 'check_readiness'):
            with pytest.raises(ToolError, match=r'^project_precondition:'):
                await first.call_tool(operation, {})
        opened = StateResponse.model_validate(
            (await first.call_tool('open_project', {})).structured_content,
        )
        with pytest.raises(ToolError, match=r'^project_precondition:'):
            await second.call_tool('open_project', {'project_id': 'other-project'})
        with pytest.raises(ToolError, match=r'^project_precondition:'):
            await second.call_tool('open_project', {'session_id': 'other-session'})
        with pytest.raises(ToolError, match=r'^project_precondition:'):
            await second.call_tool(
                'open_project',
                {'project_id': 'other-project', 'session_id': opened.session_id},
            )

        read = await first.call_tool('get_state', {})
        assert StateResponse.model_validate(read.structured_content) == opened
        for revision in (opened.session_revision - 1, opened.session_revision + 1):
            with pytest.raises(ToolError, match=r'^revision_conflict:'):
                await first.call_tool(
                    'apply_answer',
                    {'answer': 'accept', 'expected_revision': revision},
                )
            read = await first.call_tool('get_state', {})
            assert StateResponse.model_validate(read.structured_content) == opened
        answered = await first.call_tool(
            'apply_answer',
            {'answer': 'accept', 'expected_revision': opened.session_revision},
        )
        changed = StateResponse.model_validate(answered.structured_content)
        assert changed.project_id == opened.project_id
        assert changed.session_id == opened.session_id
        assert changed.decisions[0].answer == 'accept'
        assert changed.decisions[0].source.startswith('mcp:unverified:')
        assert 'proposed_candidate_id' not in changed.decisions[0].model_dump()
        reopened = StateResponse.model_validate(
            (await second.call_tool('open_project', {})).structured_content,
        )
        assert reopened == changed
        approved = await second.call_tool(
            'approve_rule',
            {
                'candidate_id': 'C2',
                'scope': 'one list operation',
                'source': 'user',
                'basis': 'selected interpretation',
                'expected_revision': changed.session_revision,
            },
        )
        state = StateResponse.model_validate(approved.structured_content)
        rule = next(
            row for row in state.artifact_results if row.kind == 'approved_rule'
        )
        assert rule.payload['source'] == 'mcp:unverified:user'
        assert rule.payload['basis'] == 'selected interpretation'


@SVCs(
    'invariant-clarification:SVC_CORE_0004',
    'invariant-clarification:SVC_CORE_APP_0002.3',
    'invariant-clarification:SVC_CORE_APP_0004',
    'invariant-clarification:SVC_CORE_APP_0004.1',
)
def test_mcp_clients_cannot_rebind_the_shared_session(tmp_path: Path) -> None:
    """Keep the original project and session even when another client opens."""
    asyncio.run(_check_mcp_session_binding(tmp_path / 'shared.sqlite3'))


async def _check_mcp_prepared_checks(database: Path) -> None:
    server = create_mcp_server(LocalVerificationService(database))
    async with Client(server) as client:
        opened = StateResponse.model_validate(
            (await client.call_tool('open_project', {})).structured_content,
        )
        requirement = opened.verification_set
        check = {
            'check_id': 'check-1',
            'change_id': 'change-1',
            'scope': requirement.requirement_revision.scope,
            'requirement_id': requirement.requirement_id,
            'revision': requirement.revision,
            'passed': True,
        }
        valid = {**check, 'svc_ids': requirement.svc_ids}
        arguments = {
            'checks': [valid],
            'change_id': 'change-1',
            'basis_id': 'basis-1',
        }
        with pytest.raises(ToolError, match='expected_revision'):
            await client.call_tool('record_prepared_checks', arguments)

        versioned = {**arguments, 'expected_revision': opened.session_revision}
        for malformed, field in (
            (check, 'svc_ids'),
            ({**valid, 'svc_ids': 'SVC_CORE_APP_0001'}, 'svc_ids'),
            ({**valid, 'passed': 'true'}, 'passed'),
            ({**valid, 'expected_mismatch': True}, 'expected_mismatch'),
        ):
            with pytest.raises(ToolError, match=field):
                await client.call_tool(
                    'record_prepared_checks',
                    {**versioned, 'checks': [malformed]},
                )

        applied = await client.call_tool('record_prepared_checks', versioned)
        recorded = StateResponse.model_validate(applied.structured_content)
        assert recorded.session_revision > opened.session_revision
        assert recorded.authorization is None
        with pytest.raises(ToolError, match=r'^revision_conflict:'):
            await client.call_tool('record_prepared_checks', versioned)
        current = await client.call_tool('get_state', {})
        assert StateResponse.model_validate(current.structured_content) == recorded


@SVCs('invariant-clarification:SVC_CORE_APP_0004.1')
def test_mcp_prepared_checks_validate_fields_and_revision(tmp_path: Path) -> None:
    """Reject malformed or stale demo evidence without advancing state."""
    asyncio.run(_check_mcp_prepared_checks(tmp_path / 'prepared.sqlite3'))


async def _assert_mcp_revision_is_strict(
    client: Client,
    operation: str,
    arguments: dict[str, object],
) -> None:
    before = StateResponse.model_validate(
        (await client.call_tool('get_state', {})).structured_content,
    )
    revision = before.session_revision
    for invalid in (float(revision), str(revision), bool(revision)):
        with pytest.raises(ToolError, match='expected_revision'):
            await client.call_tool(
                operation, {**arguments, 'expected_revision': invalid}
            )
        current = await client.call_tool('get_state', {})
        assert StateResponse.model_validate(current.structured_content) == before


async def _check_mcp_revision_types(database: Path) -> None:
    server = create_mcp_server(LocalVerificationService(database))
    async with Client(server) as client:
        opened = StateResponse.model_validate(
            (await client.call_tool('open_project', {})).structured_content,
        )
        await _assert_mcp_revision_is_strict(
            client, 'apply_answer', {'answer': 'accept'}
        )
        answered_tool = await client.call_tool(
            'apply_answer',
            {'answer': 'accept', 'expected_revision': opened.session_revision},
        )
        answered = StateResponse.model_validate(answered_tool.structured_content)
        await _assert_mcp_revision_is_strict(
            client,
            'approve_rule',
            {
                'candidate_id': 'C2',
                'scope': 'one list operation',
                'source': 'user',
                'basis': 'selected duplicate-removal interpretation',
            },
        )
        await _assert_mcp_revision_is_strict(
            client,
            'record_prepared_checks',
            {
                'checks': [prepared_check(answered)],
                'change_id': 'change-1',
                'basis_id': 'basis-1',
            },
        )


@SVCs('invariant-clarification:SVC_CORE_APP_0004.1')
def test_mcp_mutations_reject_coercible_revision_types(tmp_path: Path) -> None:
    """Reject non-integer revision inputs without changing the bound session."""
    asyncio.run(_check_mcp_revision_types(tmp_path / 'strict-revision.sqlite3'))


@pytest.mark.parametrize('host', ['192.0.2.1', '::', 'localhost.example'])
def test_mcp_runner_rejects_non_loopback_bind(
    host: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject a non-loopback bind before opening the state database."""
    database = tmp_path / 'not-opened.sqlite3'
    monkeypatch.setattr(
        FastMCP,
        'run',
        lambda *args, **kwargs: pytest.fail('must not start the HTTP listener'),
    )
    with pytest.raises(ValueError, match='loopback'):
        run_mcp_server(host=host, database_path=database)
    assert not database.exists()


@SVCs(
    'invariant-clarification:SVC_CORE_APP_0004',
    'invariant-clarification:SVC_CORE_APP_0004.2',
)
def test_mcp_http_tool_call(tmp_path: Path) -> None:
    """Call a real registered application tool through Streamable HTTP."""
    server = create_mcp_server(
        LocalVerificationService(tmp_path / 'service.sqlite3'),
    )

    async def exercise() -> None:  # noqa: WPS430
        async with asgi_client(server, transport='streamable-http') as client:
            tool_result = await client.call_tool('open_project', {})
            assert not tool_result.is_error
            structured = cast(dict[str, object], tool_result.structured_content)
            assert structured['project_id'] == 'kt-02-control-scenario'
            candidates = cast(list[dict[str, object]], structured['candidates'])
            assert candidates[0]['status'] == 'active'
            adapted = McpVerificationClient.from_fastmcp_client(client)
            state = await adapted.get_state()
            assert state.candidates[0].status is CandidateStatus.ACTIVE

    asyncio.run(exercise())


def _unstructured_state() -> ToolResult:
    return ToolResult(content='There is no machine-readable session state.')


def _undetailed_readiness_failure() -> ToolResult:
    return ToolResult(content=[], is_error=True)


async def _check_incompatible_responses() -> None:
    server = FastMCP('Incompatible verification server')
    server.tool(_unstructured_state, name='get_state', output_schema=None)
    server.tool(
        _undetailed_readiness_failure, name='check_readiness', output_schema=None
    )
    async with Client(server) as mcp_client:
        client = McpVerificationClient.from_fastmcp_client(mcp_client)
        with pytest.raises(ValueError, match='get_state returned no structured data'):
            await client.get_state()

        client = McpVerificationClient(
            partial(mcp_client.call_tool, raise_on_error=False)
        )
        with pytest.raises(RuntimeError, match='MCP tool check_readiness failed'):
            await client.check_readiness()


def test_mcp_client_rejects_incompatible_wire_responses() -> None:
    """Neither a text-only state nor an error without details is a valid response."""
    asyncio.run(_check_incompatible_responses())


@SVCs('invariant-clarification:SVC_CORE_APP_0004.1')
def test_mcp_hides_snapshot_from_storage_errors(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A failed SQLite write must not disclose the unpersisted decision."""
    database = tmp_path / 'service.sqlite3'
    service = LocalVerificationService(database)
    opened = service.open_project()
    private_basis = 'synthetic private decision detail'
    caplog.set_level(logging.INFO, logger='sqlalchemy.engine.Engine')
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute(
            'CREATE TRIGGER reject_snapshot '
            'BEFORE INSERT ON session_revisions '
            "BEGIN SELECT RAISE(ABORT, 'fixture rejected snapshot'); END",
        )

    async def exercise() -> None:  # noqa: WPS430
        server = create_mcp_server(service)
        async with asgi_client(server, transport='streamable-http') as client:
            with pytest.raises(
                ToolError, match='State database operation failed'
            ) as error:
                await client.call_tool(
                    'apply_answer',
                    {
                        'answer': 'accept',
                        'expected_revision': opened.session_revision,
                        'basis': private_basis,
                    },
                )
            assert private_basis not in str(error.value)

    asyncio.run(exercise())

    reopened = LocalVerificationService(database).open_project()
    assert reopened.session_revision == opened.session_revision
    assert not reopened.decisions
    assert 'INSERT INTO session_revisions' in caplog.text
    assert private_basis not in caplog.text


async def _open_corrupt_session(database: Path) -> None:
    server = create_mcp_server(LocalVerificationService(database))
    async with Client(server) as client:
        with pytest.raises(
            ToolError, match='State database operation failed'
        ) as failure:
            await client.call_tool('open_project', {})
        assert 'private-invalid-json' not in str(failure.value)


def test_corrupt_storage_is_not_input_error(tmp_path: Path) -> None:
    """Keep local corruption distinct from an invalid client request."""
    database = tmp_path / 'service.sqlite3'
    LocalVerificationService(database).open_project()
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute(
            'UPDATE session_revisions SET snapshot = ?', ('private-invalid-json',)
        )
    asyncio.run(_open_corrupt_session(database))
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute(
            'SELECT snapshot FROM session_revisions'
        ).fetchall() == [('private-invalid-json',)]
