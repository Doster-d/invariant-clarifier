"""Fixtures for the integration test suite."""

from pathlib import Path

import pytest
from tests.integration.workspace_fixtures import (
    NOTES_FILE,
    STAGED_NOTES,
    WORKTREE_NOTES,
    Workspace,
)


@pytest.fixture
def workspace(tmp_path: Path) -> Workspace:
    """Set up unrelated staged and unstaged work in a disposable repository."""
    root = tmp_path / 'workspace'
    root.mkdir()
    repository = Workspace(root, tmp_path / 'service.sqlite3')
    _initialize_git(repository)
    notes = root / NOTES_FILE
    notes.write_text('tracked\n')
    repository.git('add', '--', NOTES_FILE)
    repository.git('commit', '--quiet', '-m', 'chore: initialize fixture')
    notes.write_bytes(STAGED_NOTES)
    repository.git('add', '--', NOTES_FILE)
    notes.write_bytes(WORKTREE_NOTES)
    return repository


def _initialize_git(repository: Workspace) -> None:
    repository.git('init', '--quiet', '--template=')
    hooks = repository.root / '.git/hooks'
    hooks.mkdir()
    for key, setting in {
        'user.email': 'tests@example.invalid',
        'user.name': 'Integration Tests',
        'commit.gpgsign': 'false',
        'core.autocrlf': 'false',
        'core.hooksPath': str(hooks),
    }.items():
        repository.git('config', key, setting)
