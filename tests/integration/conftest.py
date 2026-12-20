"""Fixtures for the integration test suite."""

from pathlib import Path

import pytest
from tests.integration.workspace_fixtures import (
    NOTES_FILE,
    STAGED_NOTES,
    WORKTREE_NOTES,
    Workspace,
)
from tests.integration.workspace_git import initialize_git


@pytest.fixture
def workspace(tmp_path: Path) -> Workspace:
    """Set up unrelated staged and unstaged work in a disposable repository."""
    root = tmp_path / 'workspace'
    root.mkdir()
    repository = Workspace(root, tmp_path / 'service.sqlite3')
    initialize_git(root)
    notes = root / NOTES_FILE
    notes.write_text('tracked\n')
    repository.git('add', '--', NOTES_FILE)
    repository.git('commit', '--quiet', '-m', 'chore: initialize fixture')
    notes.write_bytes(STAGED_NOTES)
    repository.git('add', '--', NOTES_FILE)
    notes.write_bytes(WORKTREE_NOTES)
    return repository
