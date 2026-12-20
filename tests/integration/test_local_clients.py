"""Verify the unified MCP boundary and Textual client."""

# flake8: noqa: WPS110, WPS118, WPS202, WPS226, WPS234
import asyncio
import logging
import sqlite3
from collections.abc import Awaitable, Mapping
from contextlib import closing
from pathlib import Path
from typing import cast

import pytest
from fastmcp.exceptions import ToolError
from fastmcp.utilities.tests import asgi_client
from reqstool_python_decorators.decorators.decorators import SVCs

import invariant_clarification.service.api as service_api
from invariant_clarification.service import (
    LocalVerificationService,
    create_mcp_server,
)
from invariant_clarification.tui import (
    DuplicateRemovalApp,
    InProcessVerificationClient,
    McpVerificationClient,
)


class _FakeMcpResult:
    def __init__(
        self,
        structured_content: object = None,
        *,
        is_error: bool = False,
    ) -> None:
        self.structured_content = structured_content
        self.data = None
        self.is_error = is_error
        self.content = ['fake MCP failure']


class _FakeMcpCaller:
    def __init__(self, response: object) -> None:
        self.response = response
        self.calls: list[tuple[str, Mapping[str, object]]] = []

    async def __call__(
        self,
        name: str,
        arguments: Mapping[str, object],
    ) -> _FakeMcpResult:
        self.calls.append((name, arguments))
        return _FakeMcpResult(self.response)


@SVCs(
    'invariant-clarification:SVC_CORE_APP_0004',
    'invariant-clarification:SVC_CORE_APP_0004.2',
)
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


@SVCs(
    'invariant-clarification:SVC_CORE_APP_0004',
    'invariant-clarification:SVC_CORE_APP_0004.3',
)
def test_textual_client_renders_and_applies_answer(tmp_path: Path) -> None:  # noqa: WPS118
    """Render duplicate-removal details and accept one observation."""
    service = LocalVerificationService(tmp_path / 'service.sqlite3')
    app = DuplicateRemovalApp(InProcessVerificationClient(service))

    async def exercise() -> None:  # noqa: WPS430
        async with app.run_test() as pilot:
            assert 'Keep one copy of each value' in str(
                app.query_one('#candidates').render()
            )
            assert 'input' in str(app.query_one('#question').render())
            await pilot.click('#accept')
            assert 'accept' in str(app.query_one('#decisions').render())

    asyncio.run(exercise())


def test_textual_client_proposes_candidate_as_typed_json(
    tmp_path: Path,
) -> None:
    """Propose a candidate copied from the active state candidate."""
    service = LocalVerificationService(tmp_path / 'proposal.sqlite3')
    app = DuplicateRemovalApp(InProcessVerificationClient(service))

    async def exercise() -> None:  # noqa: WPS430
        async with app.run_test() as pilot:
            await pilot.click('#propose')
            assert 'propose' in str(app.query_one('#decisions').render())

    asyncio.run(exercise())


@SVCs('invariant-clarification:SVC_CORE_APP_0004.2')
def test_textual_client_over_streamable_http(tmp_path: Path) -> None:
    """Render and mutate state through the real MCP transport."""
    server = create_mcp_server(
        LocalVerificationService(tmp_path / 'tui-mcp.sqlite3'),
    )

    async def exercise() -> None:  # noqa: WPS430
        async with asgi_client(server, transport='streamable-http') as mcp_client:
            client = McpVerificationClient.from_fastmcp_client(mcp_client)
            app = DuplicateRemovalApp(client)
            async with app.run_test() as pilot:
                assert 'Keep one copy of each value' in str(
                    app.query_one('#candidates').render()
                )
                assert 'input' in str(app.query_one('#question').render())
                await pilot.click('#accept')
                assert 'accept' in str(app.query_one('#decisions').render())

            state = await client.get_state()
            assert state.decisions[0].answer == 'accept'

    asyncio.run(exercise())


def test_textual_client_reconnects_and_approves_persisted_proposal(
    tmp_path: Path,
) -> None:
    """Restore the decision and proposed candidate after an app reconnect."""
    database = tmp_path / 'reconnect.sqlite3'

    async def exercise() -> None:  # noqa: WPS430
        initial_service = LocalVerificationService(database)
        initial_app = DuplicateRemovalApp(
            InProcessVerificationClient(initial_service),
        )
        async with initial_app.run_test() as pilot:
            await pilot.click('#propose')

        restarted_service = LocalVerificationService(database)
        restarted_app = DuplicateRemovalApp(
            InProcessVerificationClient(restarted_service),
        )
        async with restarted_app.run_test() as pilot:
            await pilot.click('#approve')

        assert restarted_service.get_state().property_spec.status == 'approved'

    asyncio.run(exercise())


def test_textual_client_approves_the_proposed_candidate(
    tmp_path: Path,
) -> None:
    """Approve the candidate created by the proposal action."""
    service = LocalVerificationService(tmp_path / 'selected.sqlite3')
    app = DuplicateRemovalApp(InProcessVerificationClient(service))

    async def exercise() -> None:  # noqa: WPS430
        async with app.run_test() as pilot:
            await pilot.click('#propose')
            proposed_id = next(
                candidate.candidate_id
                for candidate in service.get_state().candidates
                if '-proposal-' in candidate.candidate_id
            )
            await pilot.click('#approve')

        approved_rule = next(
            result
            for result in service.get_state().artifact_results
            if result.kind == 'approved_rule'
        )
        assert approved_rule.artifact is not None
        assert approved_rule.artifact.candidate_id == proposed_id

    asyncio.run(exercise())


@SVCs(
    'invariant-clarification:SVC_CORE_APP_0004.3',
    'invariant-clarification:SVC_CORE_APP_0005',
)
def test_textual_client_preserves_observations_through_approval(
    tmp_path: Path,
) -> None:
    """Render evaluated observations and final authorization evidence."""
    server = create_mcp_server(
        LocalVerificationService(tmp_path / 'tui-observations.sqlite3'),
    )

    async def exercise() -> None:  # noqa: WPS430
        async with asgi_client(server, transport='streamable-http') as mcp_client:
            client = McpVerificationClient.from_fastmcp_client(mcp_client)
            app = DuplicateRemovalApp(client)
            async with app.run_test() as pilot:
                await pilot.click('#propose')
                await pilot.click('#accept')

                observations = str(
                    app.query_one('#observations').render(),
                )
                state = await client.get_state()
                for evaluated in state.evaluated_observations:
                    assert str(evaluated.observation.root) in observations
                    for evaluation in evaluated.evaluations:
                        assert (
                            f'{evaluation.candidate_id}={evaluation.verdict}'
                            in observations
                        )

                await pilot.click('#approve')
                artifacts = str(app.query_one('#artifacts').render())
                assert 'Authorization revision:' not in artifacts
                assert 'Approved rule revision:' in artifacts
                assert 'g2_authorization' not in artifacts

    asyncio.run(exercise())


def test_run_mcp_server_uses_streamable_http(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Run the service with the Streamable HTTP transport."""
    calls: list[dict[str, object]] = []

    class _FakeServer:  # noqa: WPS431
        def run(self, **kwargs: object) -> None:
            calls.append(kwargs)

    monkeypatch.setattr(
        service_api,
        'create_mcp_server',
        lambda service: _FakeServer(),
    )

    service_api.run_mcp_server(
        host='127.0.0.1',
        port=9010,
        database_path=tmp_path / 'runner.sqlite3',
    )

    assert calls == [
        {
            'transport': 'streamable-http',
            'host': '127.0.0.1',
            'port': 9010,
        },
    ]


@SVCs('invariant-clarification:SVC_CORE_APP_0004.2')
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

    asyncio.run(exercise())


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


def test_mcp_client_awaits_call_and_validates_structured_state(
    tmp_path: Path,
) -> None:
    """Adapt an async MCP call result into a strict state response."""
    state = LocalVerificationService(tmp_path / 'service.sqlite3').open_project()
    caller = _FakeMcpCaller(state.model_dump())

    class FakeClient:  # noqa: WPS431
        def call_tool(
            self,
            name: str,
            arguments: Mapping[str, object],
        ) -> Awaitable[object]:
            return caller(name, arguments)

    client = McpVerificationClient.from_fastmcp_client(FakeClient())

    async def exercise() -> None:  # noqa: WPS430
        received = await client.open_project()
        assert received.project_id == state.project_id
        assert caller.calls == [('open_project', {})]

    asyncio.run(exercise())


def test_mcp_client_rejects_error_result() -> None:
    """Expose an MCP tool failure instead of validating its error payload."""

    async def call_tool(  # noqa: WPS430
        name: str,
        arguments: Mapping[str, object],
    ) -> _FakeMcpResult:
        return _FakeMcpResult(is_error=True)

    client = McpVerificationClient(call_tool)

    async def exercise() -> None:  # noqa: WPS430
        with pytest.raises(RuntimeError, match='MCP tool open_project failed'):
            await client.open_project()

    asyncio.run(exercise())


def test_textual_client_renders_operation_errors() -> None:
    """Keep MCP failures visible in the application."""

    async def call_tool(  # noqa: WPS430
        name: str,
        arguments: Mapping[str, object],
    ) -> _FakeMcpResult:
        return _FakeMcpResult(is_error=True)

    app = DuplicateRemovalApp(McpVerificationClient(call_tool))

    async def exercise() -> None:  # noqa: WPS430
        async with app.run_test():
            assert 'MCP tool open_project failed' in str(
                app.query_one('#errors').render(),
            )

    asyncio.run(exercise())
