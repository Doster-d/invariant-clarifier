"""Fixtures for the integration test suite."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from fastmcp.utilities.tests import asgi_client
from sqlalchemy.exc import IntegrityError
from tests.integration import workspace_fixtures as fixtures
from tests.integration.workspace_git import git_environment, initialize_git

from invariant_clarification.persistence import artifacts
from invariant_clarification.service import create_mcp_server
from invariant_clarification.tui import McpVerificationClient


@pytest.fixture(autouse=True)
def _isolate_git(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep both fixture Git commands and service Git subprocesses isolated."""
    home = tmp_path_factory.mktemp('git-home')
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setenv('XDG_CONFIG_HOME', str(home / '.config'))
    monkeypatch.setattr(artifacts, 'git_environment', git_environment)


@pytest.fixture
def workspace(tmp_path: Path) -> fixtures.Workspace:
    """Set up unrelated staged and unstaged work in a disposable repository."""
    root = tmp_path / 'workspace'
    root.mkdir()
    repository = fixtures.Workspace(root, tmp_path / 'service.sqlite3')
    initialize_git(root)
    notes = root / fixtures.NOTES_FILE
    notes.write_text('tracked\n')
    repository.git('add', '--', fixtures.NOTES_FILE)
    repository.git('commit', '--quiet', '-m', 'chore: initialize fixture')
    notes.write_bytes(fixtures.STAGED_NOTES)
    repository.git('add', '--', fixtures.NOTES_FILE)
    notes.write_bytes(fixtures.WORKTREE_NOTES)
    return repository


@pytest.fixture
def pending(workspace: fixtures.Workspace) -> fixtures.InterruptedWrite:
    """Publish the second check while SQLite refuses to bind the commit."""
    service = workspace.service()
    previous = fixtures.submit_check(
        service, fixtures.approve_rule(service), fixtures.FIRST_CHECK
    )
    assert previous.readiness.ready
    head = workspace.head
    with (
        fixtures.reject_sqlite_write(
            workspace.database, 'UPDATE ON pending_workspace_writes'
        ),
        pytest.raises(IntegrityError, match=fixtures.SQLITE_FAILURE),
    ):
        fixtures.submit_check(service, previous, fixtures.NEXT_CHECK)
    committed = workspace.head
    assert workspace.git('rev-list', f'{head}..{committed}') == committed
    return fixtures.InterruptedWrite(service, previous, committed)


@pytest.fixture
@asynccontextmanager
async def workspace_mcp_client(
    workspace: fixtures.Workspace,
) -> AsyncGenerator[McpVerificationClient]:
    """Connect the real verification client to the workspace's ASGI transport."""
    async with asgi_client(
        create_mcp_server(workspace.service()), transport='streamable-http'
    ) as client:
        yield McpVerificationClient.from_fastmcp_client(client)
