"""Exercise the platform-specific Git I/O paths with a disposable repository."""

from os import name as os_name
from pathlib import Path
from subprocess import Popen
from time import monotonic
from unittest.mock import patch

import pytest
from tests.integration.workspace_fixtures import Workspace
from tests.integration.workspace_git import git_environment, git_text, initialize_git

from invariant_clarification.persistence.artifacts import WorkspaceArtifactRepository
from invariant_clarification.persistence.workspace import _git


def test_git_preserves_delimited_paths(workspace: Workspace) -> None:
    """Return one filter result per path, including whitespace and UTF-8 bytes."""
    paths = 'checks/первый пример.py\0checks/second.py\0'.encode()
    observed = _git.run_git(
        ['git', '-C', str(workspace.root), 'check-attr', '-z', '--stdin', 'filter'],
        environment=git_environment(),
        stdin=paths,
        allow_missing=False,
        commits=False,
    )
    expected = (
        'checks/первый пример.py\0filter\0unspecified\0'
        'checks/second.py\0filter\0unspecified\0'
    )
    assert observed == expected.encode()


@pytest.mark.skipif(os_name != 'posix', reason='requires POSIX directory names')
def test_workspace_head_at_trailing_space(tmp_path: Path) -> None:
    """Read the real base commit from a worktree whose name ends in a space."""
    root = tmp_path / 'workspace '
    root.mkdir()
    initialize_git(root)
    git_text(root, 'commit', '--quiet', '--allow-empty', '-m', 'Initial commit')
    expected_head = git_text(root, 'rev-parse', 'HEAD')

    assert WorkspaceArtifactRepository(root).workspace_head() == expected_head


def test_git_runner_reaps_timed_out_process(
    workspace: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Observe Git's actual exit status after a timeout on a locked ref."""
    target = 'refs/heads/blocked'
    (workspace.root / '.git' / f'{target}.lock').touch()
    monkeypatch.setattr(_git, '_READ_TIMEOUT', 1)

    deadline = monotonic() + 8
    with patch.object(
        Popen, 'communicate', autospec=True, side_effect=Popen.communicate
    ) as observed:
        with pytest.raises(
            _git.GitWorkspaceTimeoutError, match='Git workspace operation timed out'
        ):
            _git.run_git(
                [
                    'git',
                    '-C',
                    str(workspace.root),
                    '-c',
                    'core.filesRefLockTimeout=10000',
                    'update-ref',
                    target,
                    'HEAD',
                ],
                environment=git_environment(),
                stdin=None,
                allow_missing=False,
                commits=False,
            )
        process = observed.call_args.args[0]

    assert monotonic() < deadline, 'Git reached its own ten-second lock timeout'
    assert process.returncode not in {None, 0}
    assert not (workspace.root / '.git' / target).exists()
