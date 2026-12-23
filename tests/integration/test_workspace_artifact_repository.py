"""Verify managed artifact revisions and projection behavior in a Git workspace."""

# flake8: noqa: WPS110, WPS118, WPS210, WPS226
import json
import sqlite3
from contextlib import closing
from functools import partial
from pathlib import Path
from typing import cast

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from sqlalchemy.exc import IntegrityError
from tests.integration.artifact_fixtures import SOURCE_REVISION as _SOURCE_REVISION
from tests.integration.artifact_fixtures import artifact_payload as _artifact
from tests.integration.workspace_expectations import MANAGED_KINDS, assert_g2
from tests.integration.workspace_fixtures import (
    FIRST_CHECK,
    STAGED_NOTES,
    WORKTREE_NOTES,
    approve_rule,
    submit_check,
)
from tests.integration.workspace_git import git_bytes, initialize_git
from tests.integration.workspace_git import git_text as _git

from invariant_clarification.domain.errors import PersistenceConflictError, fail
from invariant_clarification.persistence.schema import MANAGED_REVISIONS, SQLiteDatabase
from invariant_clarification.service import LocalVerificationService
from invariant_clarification.service.artifacts import (
    ArtifactRecord,
    ArtifactRepository,
    SQLiteArtifactRepository,
    WorkspaceArtifactRepository,
)

_SQLITE_FAILURE = 'SQLite write failed'
_MANAGED_ARTIFACTS = '.invariant-clarification/artifacts'


class _RejectingSQLiteRepository(SQLiteArtifactRepository):
    def apply_revision(self, **fields: object) -> tuple[ArtifactRecord, ...]:
        """Refuse the request through the injected adapter's raw write interface."""
        fail(PersistenceConflictError, 'injected storage rejected revision')


def _git_workspace(root: Path) -> None:
    initialize_git(root)
    (root / 'README.md').write_text('unrelated\n')
    _git(root, 'add', '--', 'README.md')
    _git(root, 'commit', '--quiet', '-m', 'chore: initial project')


def _workspace_artifacts() -> dict[str, dict[str, object]]:
    return {
        kind: _artifact(kind, f'{kind}-1')
        for kind in (
            'requirement',
            'verification',
            'change',
            'decision',
            'authorization',
        )
    }


def _apply_workspace_revision(
    repository: ArtifactRepository,
    revision: int = 1,
) -> tuple[ArtifactRecord, ...]:
    return repository.apply_revision(
        project_id='project-1',
        session_id='session-1',
        revision=revision,
        expected_revision=revision - 1,
        source_verification_set_revision=_SOURCE_REVISION,
        artifacts=_workspace_artifacts(),
    )


@pytest.mark.parametrize(
    ('options', 'error', 'message'),
    [
        ('repository-and-path', ValueError, 'choose sqlite repository or sqlite path'),
        ('database-and-path', ValueError, 'choose sqlite database'),
        ('invalid-adapter', TypeError, 'must implement ArtifactRepository'),
    ],
)
def test_workspace_requires_one_valid_storage_binding(
    tmp_path: Path,
    options: str,
    error: type[Exception],
    message: str,
) -> None:
    """Reject ambiguous stores without opening a DB or altering the workspace."""
    database_path = tmp_path / 'artifacts.sqlite3'
    database = SQLiteDatabase(database_path, MANAGED_REVISIONS)
    builders = {
        'repository-and-path': partial(
            WorkspaceArtifactRepository,
            tmp_path,
            SQLiteArtifactRepository(database),
            sqlite_path=database_path,
        ),
        'database-and-path': partial(
            WorkspaceArtifactRepository,
            tmp_path,
            sqlite_path=database_path,
            sqlite_database=database,
        ),
        'invalid-adapter': partial(
            WorkspaceArtifactRepository, tmp_path, cast(ArtifactRepository, object())
        ),
    }
    with pytest.raises(error, match=message):
        builders[options]()
    assert not database_path.exists()
    assert not (tmp_path / _MANAGED_ARTIFACTS).exists()


@pytest.mark.parametrize('storage_kind', ['sqlite', 'workspace'])
def test_repository_replays_only_the_current_revision(
    tmp_path: Path, storage_kind: str
) -> None:
    """Compare exact current and historical retries through both real adapters."""
    database = tmp_path / 'artifacts.sqlite3'
    repository: ArtifactRepository
    if storage_kind == 'workspace':
        _git_workspace(tmp_path)
        repository = WorkspaceArtifactRepository(tmp_path, sqlite_path=database)
    else:
        repository = SQLiteArtifactRepository(database)

    with pytest.raises(KeyError):
        repository.load_latest(project_id='project-1', session_id='session-1')
    _apply_workspace_revision(repository)
    current = _apply_workspace_revision(repository, revision=2)
    with pytest.raises(PersistenceConflictError):
        _apply_workspace_revision(repository)
    assert _apply_workspace_revision(repository, revision=2) == current
    assert (
        repository.load_latest(project_id='project-1', session_id='session-1')
        == current
    )


def test_workspace_honors_an_injected_sqlite_write_override(tmp_path: Path) -> None:
    """Do not bypass an injected adapter's rejection with the prepared-record path."""
    _git_workspace(tmp_path)
    database = tmp_path / 'artifacts.sqlite3'
    repository = WorkspaceArtifactRepository(
        tmp_path, _RejectingSQLiteRepository(database)
    )

    with pytest.raises(PersistenceConflictError, match='injected storage rejected'):
        _apply_workspace_revision(repository)
    with pytest.raises(KeyError):
        SQLiteArtifactRepository(database).load_latest(
            project_id='project-1', session_id='session-1'
        )


def test_workspace_repository_commits_only_deterministic_managed_projections(
    tmp_path: Path,
) -> None:
    """Write all managed projections in one local commit."""
    _git_workspace(tmp_path)
    repository = WorkspaceArtifactRepository(
        tmp_path,
        SQLiteArtifactRepository(tmp_path / 'artifacts.sqlite3'),
    )

    records = _apply_workspace_revision(repository)

    assert records
    commit_id = records[0].commit_id
    assert commit_id is not None
    changed_paths = records[0].changed_paths
    assert changed_paths
    assert all(
        path.startswith('.invariant-clarification/artifacts/') for path in changed_paths
    )
    assert _git(
        tmp_path, 'show', '--format=', '--name-only', commit_id
    ).splitlines() == list(changed_paths)
    projection = tmp_path / changed_paths[0]
    assert json.loads(projection.read_text())['revision'] == 1

    head_count = len(_git(tmp_path, 'rev-list', '--all').splitlines())
    retried = _apply_workspace_revision(repository)
    assert retried == records
    assert len(_git(tmp_path, 'rev-list', '--all').splitlines()) == head_count


def test_workspace_sequential_revisions_keep_unrelated_index_and_worktree(
    tmp_path: Path,
) -> None:
    """Keep unrelated staged and unstaged edits while advancing the pointer."""
    _git_workspace(tmp_path)
    repository = WorkspaceArtifactRepository(
        tmp_path,
        sqlite_path=tmp_path / 'artifacts.sqlite3',
    )
    (tmp_path / 'staged.txt').write_bytes(STAGED_NOTES)
    _git(tmp_path, 'add', '--', 'staged.txt')
    (tmp_path / 'README.md').write_bytes(WORKTREE_NOTES)
    commits = []
    for revision in (1, 2):
        records = _apply_workspace_revision(repository, revision)
        commit_id = records[0].commit_id
        assert commit_id is not None
        commits.append(commit_id)
        assert _git(tmp_path, 'rev-parse', 'HEAD') == commit_id
        assert _git(
            tmp_path,
            'show',
            '--format=',
            '--name-only',
            commit_id,
        ).splitlines() == list(records[0].changed_paths)
        assert _git(tmp_path, 'diff', '--cached', '--name-only') == 'staged.txt'
        assert git_bytes(tmp_path, 'show', ':staged.txt') == STAGED_NOTES
        assert (tmp_path / 'staged.txt').read_bytes() == STAGED_NOTES
        assert (tmp_path / 'README.md').read_bytes() == WORKTREE_NOTES
    assert commits[0] != commits[1]
    pointer = tmp_path / '.invariant-clarification/artifacts/current.json'
    assert json.loads(pointer.read_text())['revision'] == 2  # noqa: PLR2004
    latest = repository.load_latest(project_id='project-1', session_id='session-1')
    assert latest[0].commit_id == commits[1]


def test_workspace_replaces_pointer_without_changing_hard_link(tmp_path: Path) -> None:
    """Keep the original pointer content in a separate hard link."""
    _git_workspace(tmp_path)
    repository = WorkspaceArtifactRepository(tmp_path)
    _apply_workspace_revision(repository)
    pointer = tmp_path / _MANAGED_ARTIFACTS / 'current.json'
    saved_pointer = tmp_path / 'saved-pointer.json'
    saved_pointer.hardlink_to(pointer)
    original = saved_pointer.read_bytes()

    _apply_workspace_revision(repository, revision=2)

    assert saved_pointer.read_bytes() == original
    assert json.loads(pointer.read_bytes())['revision'] == 2  # noqa: PLR2004


def test_workspace_rejects_existing_revision_files_before_writing(
    tmp_path: Path,
) -> None:
    """An existing immutable file prevents writing the rest of the revision."""
    _git_workspace(tmp_path)
    repository = WorkspaceArtifactRepository(tmp_path)
    managed = tmp_path / _MANAGED_ARTIFACTS
    revisions = managed / 'revisions' / '1'
    revisions.mkdir(parents=True)
    existing = revisions / 'authorization.json'
    content = (
        json.dumps(
            {
                'artifact_id': 'authorization-1',
                'kind': 'authorization',
                'payload': {'id': 'authorization-1'},
                'project_id': 'project-1',
                'revision': 1,
                'session_id': 'session-1',
                'source_verification_set_revision': _SOURCE_REVISION,
                'status': 'committed',
            },
            indent=2,
            sort_keys=True,
        )
        + '\n'
    )
    existing.write_text(content)
    (tmp_path / '.gitignore').write_text(f'/{existing.relative_to(tmp_path)}\n')

    with pytest.raises(PersistenceConflictError):
        _apply_workspace_revision(repository)

    assert list(revisions.iterdir()) == [existing]
    assert existing.read_text() == content
    assert not (managed / 'current.json').exists()


def test_workspace_rejects_ignored_destination_before_writing(tmp_path: Path) -> None:
    """Do not leave partial projections when the destination is ignored."""
    _git_workspace(tmp_path)
    (tmp_path / '.gitignore').write_text('artifacts/\n')
    head = _git(tmp_path, 'rev-parse', 'HEAD')
    repository = WorkspaceArtifactRepository(tmp_path)

    with pytest.raises(PersistenceConflictError, match='ignored'):
        _apply_workspace_revision(repository)

    assert not (tmp_path / _MANAGED_ARTIFACTS).exists()
    assert _git(tmp_path, 'rev-parse', 'HEAD') == head


def test_workspace_rejects_parent_git_repository(tmp_path: Path) -> None:
    """Require the configured directory to be the Git worktree root."""
    _git_workspace(tmp_path)
    nested = tmp_path / 'nested'
    nested.mkdir()
    head = _git(tmp_path, 'rev-parse', 'HEAD')
    repository = WorkspaceArtifactRepository(nested)

    with pytest.raises(PersistenceConflictError, match='worktree root'):
        _apply_workspace_revision(repository)

    assert not (nested / _MANAGED_ARTIFACTS).exists()
    assert _git(tmp_path, 'rev-parse', 'HEAD') == head


def test_workspace_ignores_inherited_git_index(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only the project's ordinary index should record the managed commit."""
    _git_workspace(tmp_path)
    alternate_index = tmp_path / 'alternate-index'
    original_index = (tmp_path / '.git/index').read_bytes()
    alternate_index.write_bytes(original_index)
    repository = WorkspaceArtifactRepository(tmp_path)

    with monkeypatch.context() as context:
        context.setenv('GIT_INDEX_FILE', str(alternate_index))
        records = _apply_workspace_revision(repository)

    assert alternate_index.read_bytes() == original_index
    assert _git(tmp_path, 'status', '--porcelain', '--', _MANAGED_ARTIFACTS) == ''
    assert _git(tmp_path, 'rev-parse', 'HEAD') == records[0].commit_id


def test_workspace_recovers_from_rejected_commit(tmp_path: Path) -> None:
    """Restore the prior managed revision after a hook rejects a commit."""
    _git_workspace(tmp_path)
    repository = WorkspaceArtifactRepository(tmp_path)
    first = _apply_workspace_revision(repository)
    pointer = tmp_path / _MANAGED_ARTIFACTS / 'current.json'
    original = pointer.read_bytes()
    (tmp_path / 'staged.txt').write_bytes(STAGED_NOTES)
    _git(tmp_path, 'add', '--', 'staged.txt')
    (tmp_path / 'README.md').write_bytes(WORKTREE_NOTES)
    hook = tmp_path / '.git/hooks/pre-commit'
    hook.write_text('#!/bin/sh\nprintf "test commit rejection\\n" >&2\nexit 1\n')
    hook.chmod(0o700)

    with pytest.raises(RuntimeError, match='Git workspace operation failed'):
        _apply_workspace_revision(repository, revision=2)

    assert pointer.read_bytes() == original
    assert _git(tmp_path, 'status', '--porcelain', '--', _MANAGED_ARTIFACTS) == ''
    assert _git(tmp_path, 'rev-parse', 'HEAD') == first[0].commit_id
    assert _git(tmp_path, 'diff', '--cached', '--name-only') == 'staged.txt'
    assert git_bytes(tmp_path, 'show', ':staged.txt') == STAGED_NOTES
    assert (tmp_path / 'README.md').read_bytes() == WORKTREE_NOTES
    assert (
        repository.load_latest(project_id='project-1', session_id='session-1') == first
    )

    hook.unlink()
    second = _apply_workspace_revision(repository, revision=2)
    assert second[0].commit_id != first[0].commit_id


def _fail_workspace_revision(root: Path, database: Path, revision: int) -> str:
    repository = WorkspaceArtifactRepository(root, sqlite_path=database)
    with closing(sqlite3.connect(database)) as connection:
        connection.execute(
            'CREATE TRIGGER fail_write BEFORE INSERT ON managed_artifact_revisions '
            f"BEGIN SELECT RAISE(ABORT, '{_SQLITE_FAILURE}'); END",
        )
        with pytest.raises(IntegrityError, match=_SQLITE_FAILURE):
            _apply_workspace_revision(repository, revision)
        connection.execute('DROP TRIGGER fail_write')
    return _git(root, 'rev-parse', 'HEAD')


def test_workspace_reconciles_exact_commit_after_sqlite_failure(
    tmp_path: Path,
) -> None:
    """A fresh adapter retries only the revision already committed to Git."""
    _git_workspace(tmp_path)
    database = tmp_path / 'artifacts.sqlite3'
    with pytest.raises(KeyError):
        SQLiteArtifactRepository(database).load_latest(
            project_id='project-1',
            session_id='session-1',
        )
    head = _fail_workspace_revision(tmp_path, database, revision=1)
    (tmp_path / 'README.md').write_text('unrelated later edit\n')
    _git(tmp_path, 'commit', '--quiet', '-m', 'docs: edit README', '--', 'README.md')
    unrelated_head = _git(tmp_path, 'rev-parse', 'HEAD')
    fresh = WorkspaceArtifactRepository(tmp_path, sqlite_path=database)
    records = _apply_workspace_revision(fresh)
    assert records[0].commit_id == head
    assert fresh.load_latest(project_id='project-1', session_id='session-1') == records
    assert _git(tmp_path, 'rev-parse', 'HEAD') == unrelated_head
    with pytest.raises(PersistenceConflictError):
        fresh.apply_revision(
            project_id='project-1',
            session_id='session-1',
            revision=1,
            expected_revision=0,
            source_verification_set_revision=_SOURCE_REVISION,
            artifacts={'requirement': _artifact('requirement', 'different')},
        )
    assert _git(tmp_path, 'rev-parse', 'HEAD') == unrelated_head
    second_head = _fail_workspace_revision(tmp_path, database, revision=2)
    restarted = WorkspaceArtifactRepository(tmp_path, sqlite_path=database)
    recovered = _apply_workspace_revision(restarted, revision=2)
    assert recovered[0].commit_id == second_head
    assert _git(tmp_path, 'rev-parse', 'HEAD') == second_head
    latest = restarted.load_latest(project_id='project-1', session_id='session-1')
    assert latest == recovered
    first_projection = (
        tmp_path / '.invariant-clarification/artifacts/revisions/1/requirement.json'
    )
    assert json.loads(first_projection.read_text())['revision'] == 1


def test_workspace_rejects_managed_symlink_without_external_write(
    tmp_path: Path,
) -> None:
    """Never follow a revision directory link into another tree."""
    _git_workspace(tmp_path)
    (tmp_path / '.gitignore').write_text(
        '.invariant-clarification/artifacts/revisions/1\n',
    )
    repository = WorkspaceArtifactRepository(
        tmp_path,
        sqlite_path=tmp_path / 'artifacts.sqlite3',
    )
    outside = tmp_path.parent / f'{tmp_path.name}-outside'
    outside.mkdir()
    managed = tmp_path / '.invariant-clarification/artifacts/revisions'
    managed.mkdir(parents=True)
    (managed / '1').symlink_to(outside, target_is_directory=True)
    with pytest.raises(PersistenceConflictError):
        _apply_workspace_revision(repository)
    assert list(outside.iterdir()) == []


def test_workspace_repository_rejects_dirty_managed_files(
    tmp_path: Path,
) -> None:
    """Do not overwrite a pre-existing managed worktree change."""
    _git_workspace(tmp_path)
    repository = WorkspaceArtifactRepository(
        tmp_path,
        SQLiteArtifactRepository(tmp_path / 'artifacts.sqlite3'),
    )
    _apply_workspace_revision(repository)
    managed_file = tmp_path / '.invariant-clarification/artifacts/current.json'
    managed_file.write_text('user-owned change\n')
    head = _git(tmp_path, 'rev-parse', 'HEAD')

    with pytest.raises(PersistenceConflictError, match='managed'):
        _apply_workspace_revision(repository, revision=2)

    assert managed_file.read_text() == 'user-owned change\n'
    assert _git(tmp_path, 'rev-parse', 'HEAD') == head


def test_workspace_repository_rejects_stale_and_conflicting_revisions(
    tmp_path: Path,
) -> None:
    """Reject stale and conflicting immutable workspace revisions."""
    _git_workspace(tmp_path)
    repository = WorkspaceArtifactRepository(
        tmp_path,
        SQLiteArtifactRepository(tmp_path / 'artifacts.sqlite3'),
    )
    _apply_workspace_revision(repository)
    head = _git(tmp_path, 'rev-parse', 'HEAD')

    with pytest.raises(PersistenceConflictError):
        repository.apply_revision(
            project_id='project-1',
            session_id='session-1',
            revision=2,
            expected_revision=0,
            source_verification_set_revision=_SOURCE_REVISION,
            artifacts=_workspace_artifacts(),
        )
    conflicting = _workspace_artifacts()
    conflicting['requirement'] = _artifact('requirement', 'different')
    with pytest.raises(PersistenceConflictError):
        repository.apply_revision(
            project_id='project-1',
            session_id='session-1',
            revision=1,
            expected_revision=0,
            source_verification_set_revision=_SOURCE_REVISION,
            artifacts=conflicting,
        )

    assert _git(tmp_path, 'rev-parse', 'HEAD') == head
    assert not (tmp_path / '.invariant-clarification/artifacts/revisions/2').exists()


@SVCs(
    'invariant-clarification:SVC_CORE_APP_0003',
    'invariant-clarification:SVC_CORE_APP_0003.3',
)
def test_service_restores_managed_artifacts_after_restart(tmp_path: Path) -> None:
    """Retain the managed artifact links to a ready revision after reopening."""
    database = tmp_path / 'service.sqlite3'
    service = LocalVerificationService(database)
    approved = approve_rule(service)
    authorized = submit_check(service, approved, FIRST_CHECK)
    restarted = LocalVerificationService(database).open_project()

    assert_g2(restarted, FIRST_CHECK)
    assert restarted.session_revision == approved.session_revision + 1
    links = [
        result for result in restarted.artifact_results if result.kind in MANAGED_KINDS
    ]
    assert sorted(result.kind for result in links) == list(MANAGED_KINDS)
    assert {
        (
            result.project_id,
            result.session_id,
            result.revision,
            result.source_verification_set_revision,
        )
        for result in links
    } == {
        (
            approved.project_id,
            approved.session_id,
            restarted.session_revision,
            approved.verification_set.revision,
        )
    }
    assert restarted.artifact_results == authorized.artifact_results
    _git_workspace(tmp_path)
    workspace = LocalVerificationService(
        database,
        artifact_repository=WorkspaceArtifactRepository(
            tmp_path,
            sqlite_path=tmp_path / 'workspace-artifacts.sqlite3',
        ),
    ).open_project()
    assert workspace.authorization is None
    assert workspace.readiness.ready is False
