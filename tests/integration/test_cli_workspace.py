"""Verify CLI workspace selection through managed Git publication."""

# flake8: noqa: WPS118
import asyncio
from functools import partialmethod

import pytest
from fastmcp import FastMCP
from fastmcp.utilities.tests import asgi_client
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.integration.mcp_fixtures import approve_over_client, prepared_check
from tests.integration.workspace_fixtures import POINTER_PATH, Workspace

from invariant_clarification import cli
from invariant_clarification.service.models import StateResponse
from invariant_clarification.tui import McpVerificationClient


async def _publish_workspace_g2(server: FastMCP) -> StateResponse:
    async with asgi_client(server, transport='streamable-http') as mcp_client:
        client = McpVerificationClient.from_fastmcp_client(mcp_client)
        approved = await approve_over_client(client)
        return await client.record_prepared_checks(
            [prepared_check(approved)],
            'change-1',
            'basis-1',
            approved.session_revision,
        )


def _run_workspace_server(
    server: FastMCP,
    captured: list[StateResponse],
    *,
    transport: str,
    host: str,
    port: int,
    **_options: object,
) -> None:
    assert (transport, host, port) == ('streamable-http', '127.0.0.1', 9010)
    captured.append(asyncio.run(_publish_workspace_g2(server)))


def _assert_publication(recorded: StateResponse, workspace: Workspace) -> None:
    assert recorded.readiness.ready
    published = next(
        artifact for artifact in recorded.artifact_results if artifact.commit_id
    )
    assert published.commit_id == workspace.head
    assert str(POINTER_PATH) in published.changed_paths
    assert str(POINTER_PATH) in workspace.changed_paths(workspace.head)
    assert workspace.service().open_project().authorization == recorded.authorization


@SVCs('invariant-clarification:SVC_CORE_APP_0004.2')
def test_serve_cli_publishes_g2_in_selected_workspace(
    monkeypatch: pytest.MonkeyPatch,
    workspace: Workspace,
) -> None:
    """Run the real server and expose the commit produced in the CLI's workspace."""
    initial_head = workspace.head
    captured: list[StateResponse] = []
    monkeypatch.chdir(workspace.database.parent)
    monkeypatch.setattr(FastMCP, 'run', partialmethod(_run_workspace_server, captured))

    cli.main(
        [
            'serve',
            '--host',
            '127.0.0.1',
            '--port',
            '9010',
            '--database',
            str(workspace.database),
            '--project-root',
            str(workspace.root),
        ]
    )

    assert len(captured) == 1
    assert workspace.head != initial_head
    _assert_publication(captured[0], workspace)
