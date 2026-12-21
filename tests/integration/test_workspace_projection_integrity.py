"""Reject Git histories that cannot prove the SQLite-backed managed revision."""

import sqlite3
from contextlib import closing

import pytest
from tests.integration.artifact_fixtures import (
    END_OPTIONS,
    SOURCE_REVISION,
    artifact_payload,
)
from tests.integration.workspace_expectations import (
    MANAGED_KINDS,
    assert_unrelated_work_preserved,
)
from tests.integration.workspace_fixtures import POINTER_PATH, Workspace
from tests.integration.workspace_git import git_bytes

from invariant_clarification.domain.errors import (
    PersistenceConflictError,
    StoredStateError,
)
from invariant_clarification.service.artifacts import (
    ArtifactRecord,
    WorkspaceArtifactRepository,
)

_PROJECT_ID = 'project-1'
_SESSION_ID = 'session-1'
_CHANGE = 'change'
_MANAGED = POINTER_PATH.parent.as_posix()
_REQUIREMENT = f'{_MANAGED}/revisions/1/requirement.json'
_MESSAGE = '-m'


def _apply(
    repository: WorkspaceArtifactRepository,
    revision: int = 1,
) -> tuple[ArtifactRecord, ...]:
    return repository.apply_revision(
        project_id=_PROJECT_ID,
        session_id=_SESSION_ID,
        revision=revision,
        expected_revision=revision - 1,
        source_verification_set_revision=SOURCE_REVISION,
        artifacts={kind: artifact_payload(kind, f'{kind}-1') for kind in MANAGED_KINDS},
    )


def _latest(repository: WorkspaceArtifactRepository) -> tuple[ArtifactRecord, ...]:
    return repository.load_latest(project_id=_PROJECT_ID, session_id=_SESSION_ID)


@pytest.fixture
def repository(workspace: Workspace) -> WorkspaceArtifactRepository:
    """Use the real Git worktree and separate SQLite store."""
    return WorkspaceArtifactRepository(workspace.root, sqlite_path=workspace.database)


def _assert_managed_clean(workspace: Workspace) -> None:
    assert workspace.git('status', '--porcelain', END_OPTIONS, _MANAGED) == ''


def _move_head(workspace: Workspace, commit: str, previous: str) -> None:
    workspace.git('update-ref', 'HEAD', commit, previous)


def _rewrite_history(workspace: Workspace, history: str, base: str) -> None:
    if history in {'root-commit', 'merge-commit'}:
        parents = ()
        if history == 'merge-commit':
            alternate = workspace.git(
                'commit-tree',
                f'{base}^{{tree}}',
                '-p',
                base,
                _MESSAGE,
                'alternative base',
            )
            parents = ('-p', base, '-p', alternate)
        tree = workspace.git('rev-parse', 'HEAD^{tree}')
        _move_head(
            workspace,
            workspace.git('commit-tree', tree, *parents, _MESSAGE, history),
            workspace.head,
        )
        return
    if history == 'later-managed-file':
        extra = f'{_MANAGED}/extra.json'
        options = (_MESSAGE, 'add managed file')
    else:
        extra = 'unexpected.txt'
        options = ('--amend', '--no-edit')
    (workspace.root / extra).write_text('{}\n')
    workspace.git('add', END_OPTIONS, extra)
    workspace.git('commit', *options, END_OPTIONS, extra)


class TestProjectionIntegrity:
    """Require both exact projection bytes and an eligible commit history."""

    @pytest.mark.parametrize('target', ['pointer', 'projection', 'missing'])
    def test_committed_projection_drift(
        self, workspace: Workspace, repository: WorkspaceArtifactRepository, target: str
    ) -> None:
        """A later managed edit cannot impersonate the artifact-writing commit."""
        original = _apply(repository)[0].commit_id
        path = workspace.root / _REQUIREMENT
        if target == 'pointer':
            path = workspace.root / POINTER_PATH
            path.write_text(path.read_text().replace('"revision": 1', '"revision": 2'))
        elif target == 'missing':
            path.unlink()
        else:
            path.write_text('{}\n')
        workspace.git(
            'commit',
            _MESSAGE,
            'tamper projection',
            END_OPTIONS,
            path.relative_to(workspace.root).as_posix(),
        )
        changed_head = workspace.head
        assert changed_head != original
        with pytest.raises(PersistenceConflictError):
            repository.load_latest(project_id=_PROJECT_ID, session_id=_SESSION_ID)
        with pytest.raises(PersistenceConflictError):
            _apply(repository)
        assert workspace.head == changed_head
        assert_unrelated_work_preserved(workspace)

    def test_noncanonical_commit_line_endings(
        self, workspace: Workspace, repository: WorkspaceArtifactRepository
    ) -> None:
        """Do not restore Git metadata for LF projections committed with CRLF."""
        _apply(repository)
        projection = workspace.root / _REQUIREMENT
        canonical = projection.read_bytes()
        noncanonical = canonical.replace(b'\n', b'\r\n')
        projection.write_bytes(noncanonical)
        workspace.git('commit', '--amend', '--no-edit', END_OPTIONS, _REQUIREMENT)
        assert git_bytes(workspace.root, 'show', f'HEAD:{_REQUIREMENT}') == noncanonical
        # Keep the working copy canonical without changing the commit or Git status.
        workspace.git('update-index', '--assume-unchanged', END_OPTIONS, _REQUIREMENT)
        projection.write_bytes(canonical)
        _assert_managed_clean(workspace)

        with pytest.raises(
            PersistenceConflictError, match='committed projection content mismatch'
        ):
            _latest(repository)
        assert_unrelated_work_preserved(workspace)

    @pytest.mark.parametrize(
        ('history', 'message'),
        [
            ('later-managed-file', 'committed managed tree changed'),
            ('extra-path-in-commit', 'managed commit paths differ'),
            ('root-commit', 'managed commit must have one parent'),
            ('merge-commit', 'managed commit must have one parent'),
        ],
    )
    def test_clean_worktree_requires_proof(
        self,
        workspace: Workspace,
        repository: WorkspaceArtifactRepository,
        history: str,
        message: str,
    ) -> None:
        """Reject clean projections with unrelated changes or an ambiguous parent."""
        base = workspace.head
        verified = _apply(repository)
        original = workspace.head
        _rewrite_history(workspace, history, base)
        changed_head = workspace.head
        _assert_managed_clean(workspace)

        with pytest.raises(PersistenceConflictError, match=message):
            _latest(repository)
        with pytest.raises(PersistenceConflictError, match=message):
            _apply(repository, revision=2)
        assert workspace.head == changed_head
        assert not (workspace.root / _MANAGED / 'revisions/2').exists()
        assert_unrelated_work_preserved(workspace)

        _move_head(workspace, original, changed_head)
        workspace.git(
            'restore',
            '--source',
            'HEAD',
            '--staged',
            '--worktree',
            END_OPTIONS,
            _MANAGED,
        )
        assert _latest(repository) == verified

    def test_ignored_copies_without_git_history(
        self, workspace: Workspace, repository: WorkspaceArtifactRepository
    ) -> None:
        """Matching but untracked files cannot authorize records after a ref rewind."""
        base = workspace.head
        verified = _apply(repository)
        original = workspace.head
        (workspace.root / '.gitignore').write_text(f'/{_MANAGED}/\n')
        _move_head(workspace, base, original)
        workspace.git('rm', '--cached', '-r', END_OPTIONS, _MANAGED)
        _assert_managed_clean(workspace)

        message = 'managed projection commit missing'
        with pytest.raises(PersistenceConflictError, match=message):
            _latest(repository)
        with pytest.raises(PersistenceConflictError, match=message):
            _apply(repository)
        assert workspace.head == base

        _move_head(workspace, original, base)
        workspace.git('restore', '--staged', '--source', 'HEAD', END_OPTIONS, _MANAGED)
        assert _latest(repository) == verified

    @pytest.mark.parametrize(
        ('stored_payload', 'error', 'message'),
        [
            ('{', StoredStateError, 'invalid stored managed artifact revision'),
            (
                '{"native_files_format":"unsupported"}',
                PersistenceConflictError,
                'invalid native metadata format',
            ),
        ],
    )
    def test_invalid_storage_is_not_absent(
        self,
        workspace: Workspace,
        repository: WorkspaceArtifactRepository,
        stored_payload: str,
        error: type[Exception],
        message: str,
    ) -> None:
        """Distinguish invalid stored data from a legitimate first publication."""
        verified = _apply(repository)
        first = workspace.head
        update = 'UPDATE managed_artifact_revisions SET payload = ? WHERE kind = ?'
        with closing(sqlite3.connect(workspace.database)) as connection:
            connection.execute(update, (stored_payload, _CHANGE))
            connection.commit()
            with pytest.raises(error, match=message):
                _latest(repository)
            with pytest.raises(error, match=message):
                _apply(repository, revision=2)
            assert workspace.head == first
            _assert_managed_clean(workspace)
            connection.execute(update, ('{"id":"change-1"}', _CHANGE))
            connection.commit()
        assert _latest(repository) == verified
        assert _apply(repository, revision=2)[0].commit_id == workspace.head
