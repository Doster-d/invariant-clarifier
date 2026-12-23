"""Verify MCP client failures, event loop progress, and G2 readiness."""

# flake8: noqa: WPS110, WPS118, WPS202, WPS226, WPS234
import asyncio
from functools import partial
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest
from fastmcp import Client, FastMCP
from fastmcp.exceptions import ToolError
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.integration.mcp_fixtures import approve_over_client, prepared_check

from invariant_clarification.domain.enums import ClarificationAnswer
from invariant_clarification.domain.errors import RevisionConflictError, fail
from invariant_clarification.service import (
    LocalVerificationService,
    create_mcp_server,
)
from invariant_clarification.service.models import StateResponse
from invariant_clarification.tui import (
    McpVerificationClient,
    VerificationClient,
    VerificationRejectedError,
)

_EVENT_TIMEOUT = 3


async def _exercise_mcp_g2(server: FastMCP) -> None:
    async with Client(server) as mcp_client:
        client = McpVerificationClient.from_fastmcp_client(mcp_client)
        approved = await approve_over_client(client)
        check = prepared_check(approved)
        revision = approved.session_revision
        with pytest.raises(RevisionConflictError):
            await client.record_prepared_checks(
                [check], 'change-1', 'basis-1', revision - 1
            )
        with pytest.raises(VerificationRejectedError):
            await client.record_prepared_checks(
                [dict(check, scope='unrelated scope')], 'change-1', 'basis-1', revision
            )
        unchanged = await client.get_state()
        assert unchanged.session_revision == revision
        assert unchanged.authorization is None

        failed = await client.record_prepared_checks(
            [dict(check, passed=False)], 'change-1', 'basis-1', revision
        )
        assert failed.authorization is None
        readiness = await client.check_readiness()
        assert not readiness.ready
        assert 'g2_not_authorized' in {entry.code for entry in readiness.diagnostics}

        recorded = await client.record_prepared_checks(
            [check], 'change-1', 'basis-1', failed.session_revision
        )
        assert recorded.authorization is not None
        assert recorded.authorization.level == 'G2'
        assert recorded.authorization.change.change_id == 'change-1'
        assert recorded.authorization.basis.basis_id == 'basis-1'
        assert recorded.authorization.prepared_checks[0].model_dump() == check
        g2_result = next(
            result
            for result in recorded.artifact_results
            if result.kind == 'g2_authorization'
        )
        assert g2_result.payload['evidence_mode'] == 'demo'
        assert (await client.check_readiness()).ready


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
def test_mcp_checks_control_g2_readiness(tmp_path: Path) -> None:
    """Reject stale and unlinked checks and grant G2 only after a passing check."""
    server = create_mcp_server(LocalVerificationService(tmp_path / 'g2.sqlite3'))
    asyncio.run(_exercise_mcp_g2(server))


async def _assert_answer_failures(client: VerificationClient) -> None:
    opened = await client.open_project('other-project', 'other-session')
    assert (opened.project_id, opened.session_id) == ('other-project', 'other-session')
    with pytest.raises(RevisionConflictError):
        await client.apply_answer(
            ClarificationAnswer.ACCEPT, opened.session_revision + 1
        )
    with pytest.raises(VerificationRejectedError):
        await client.apply_answer('propose', opened.session_revision)
    unchanged = await client.get_state()
    assert unchanged.session_revision == opened.session_revision
    assert not unchanged.decisions


async def _exercise_answer_failures(server: FastMCP) -> None:
    async with Client(server) as mcp_client:
        await _assert_answer_failures(
            McpVerificationClient.from_fastmcp_client(mcp_client),
        )
        invoke_for_results = partial(mcp_client.call_tool, raise_on_error=False)
        await _assert_answer_failures(McpVerificationClient(invoke_for_results))


@SVCs('invariant-clarification:SVC_CORE_APP_0004.1')
def test_mcp_client_decodes_answer_failures(tmp_path: Path) -> None:
    """Expose typed failures from both tool exceptions and error results."""
    server = create_mcp_server(
        LocalVerificationService(tmp_path / 'answer-failures.sqlite3'),
    )
    asyncio.run(_exercise_answer_failures(server))


async def _exercise_uncoded_failures(database: Path) -> None:
    server = create_mcp_server(LocalVerificationService(database))
    async with Client(server) as mcp_client:
        client = McpVerificationClient.from_fastmcp_client(mcp_client)
        with pytest.raises(ToolError, match='State database operation failed'):
            await client.open_project()

        client = McpVerificationClient(
            partial(mcp_client.call_tool, raise_on_error=False)
        )
        with pytest.raises(RuntimeError, match='MCP tool open_project failed') as error:
            await client.open_project()
        assert 'State database operation failed' in str(error.value)


def test_mcp_client_preserves_uncoded_storage_failure(tmp_path: Path) -> None:
    """Keep an unexpected storage failure distinct from an application rejection."""
    database = tmp_path / 'invalid.sqlite3'
    database.write_bytes(b'not a SQLite database')
    asyncio.run(_exercise_uncoded_failures(database))


async def _read_decoded_data(
    mcp_client: Client, name: str, arguments: dict[str, object]
) -> SimpleNamespace:
    result = await mcp_client.call_tool(name, arguments)
    return SimpleNamespace(data=result.data)


def _state_as_json(service: LocalVerificationService) -> dict[str, object]:
    return service.get_state().model_dump(mode='json')


async def _exercise_decoded_data(database: Path) -> None:
    service = LocalVerificationService(database)
    opened = service.open_project()
    server = FastMCP('Verification without an output schema')
    server.tool(partial(_state_as_json, service), name='get_state', output_schema=None)
    async with Client(server) as mcp_client:
        client = McpVerificationClient(partial(_read_decoded_data, mcp_client))
        assert await client.get_state() == opened


def test_mcp_client_accepts_decoded_state_without_raw_content(tmp_path: Path) -> None:
    """Read real persisted state through a caller exposing only decoded MCP data."""
    asyncio.run(_exercise_decoded_data(tmp_path / 'decoded.sqlite3'))


class _BlockedReadService(LocalVerificationService):
    def __init__(self, path: Path, started: Event, released: Event) -> None:
        super().__init__(path)
        self._started = started
        self._released = released

    def get_state(self) -> StateResponse:
        """Block this server operation until the client loop releases it."""
        self._started.set()
        if not self._released.wait(_EVENT_TIMEOUT):
            fail(TimeoutError, 'event loop did not release the service read')
        return super().get_state()


async def _check_event_loop_progress(
    server: FastMCP,
    started: Event,
    released: Event,
) -> None:
    async with Client(server) as mcp_client:
        client = McpVerificationClient.from_fastmcp_client(mcp_client)
        opened = await client.open_project()
        async with asyncio.TaskGroup() as group:
            pending = group.create_task(client.get_state())
            try:
                assert await asyncio.to_thread(started.wait, _EVENT_TIMEOUT)
                assert not pending.done()
            finally:
                released.set()
        assert pending.result() == opened


def test_mcp_client_yields_while_service_read_is_blocked(tmp_path: Path) -> None:
    """Keep the loop responsive until it signals the controlled read to finish."""
    started, released = Event(), Event()
    server = create_mcp_server(
        _BlockedReadService(tmp_path / 'event-loop.sqlite3', started, released),
    )
    asyncio.run(_check_event_loop_progress(server, started, released))


async def _assert_extra_fields_rejected(client: VerificationClient) -> None:
    opened = await client.open_project()
    check = prepared_check(opened)
    for field in ('expected_mismatch', 'unrelated_field'):
        invalid = {**check, 'passed': False, field: True}
        with pytest.raises(
            VerificationRejectedError, match='invalid prepared check fields'
        ):
            await client.record_prepared_checks(
                [invalid], 'change-1', 'basis-1', opened.session_revision
            )
        assert await client.get_state() == opened


async def _exercise_extra_field_rejection(server: FastMCP) -> None:
    async with Client(server) as mcp_client:
        await _assert_extra_fields_rejected(
            McpVerificationClient.from_fastmcp_client(mcp_client),
        )


def test_mcp_client_rejects_extra_prepared_check_fields(tmp_path: Path) -> None:
    """Reject extra demo fields without changing the state or granting G2."""
    server = create_mcp_server(
        LocalVerificationService(tmp_path / 'extra-fields.sqlite3'),
    )
    asyncio.run(_exercise_extra_field_rejection(server))
