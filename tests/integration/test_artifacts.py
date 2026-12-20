"""Verify managed artifact revision persistence and G2 gating."""

# flake8: noqa: WPS110, WPS118, WPS210, WPS226, WPS420
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from sqlalchemy.exc import IntegrityError
from tests.integration.workspace_fixtures import STAGED_NOTES, WORKTREE_NOTES
from tests.integration.workspace_git import git_bytes, git_text, initialize_git

from invariant_clarification.domain.errors import PersistenceConflictError
from invariant_clarification.service import LocalVerificationService
from invariant_clarification.service.artifacts import (
    ArtifactRecord,
    SQLiteArtifactRepository,
    WorkspaceArtifactRepository,
)

_SOURCE_REVISION = 7
_ARTIFACT_FAILURE = 'artifact operation failed'
_SQLITE_FAILURE = 'SQLite write failed'
_MANAGED_ARTIFACTS = '.invariant-clarification/artifacts'


def _artifact(kind: str, artifact_id: str) -> dict[str, object]:
    return {
        'kind': kind,
        'artifact_id': artifact_id,
        'status': 'committed',
        'payload': {'id': artifact_id},
    }


def _git(root: Path, *arguments: str) -> str:
    return git_text(root, *arguments)


def _git_workspace(root: Path) -> None:
    initialize_git(root)
    (root / 'README.md').write_text('unrelated\n')
    _git(root, 'add', '--', 'README.md')
    _git(root, 'commit', '--quiet', '-m', 'chore: initial project')


def test_artifact_revision_records_named_ids_and_source_binding(
    tmp_path: Path,
) -> None:
    """Store each named artifact with its project and verification binding."""
    repository = SQLiteArtifactRepository(tmp_path / 'artifacts.sqlite3')

    records = repository.apply_revision(
        project_id='project-1',
        session_id='session-1',
        revision=1,
        expected_revision=0,
        source_verification_set_revision=_SOURCE_REVISION,
        artifacts={
            'requirement': _artifact('requirement', 'REQ-1'),
            'verification': _artifact('verification', 'VER-1'),
        },
    )

    assert {record.artifact_id for record in records} == {'REQ-1', 'VER-1'}
    assert all(record.project_id == 'project-1' for record in records)
    assert all(record.session_id == 'session-1' for record in records)
    assert all(
        record.source_verification_set_revision == _SOURCE_REVISION
        for record in records
    )
    assert {record.revision_id for record in records} == {
        'REQ-1:1',
        'VER-1:1',
    }


def test_artifact_revision_rejects_stale_and_conflicting_reapplication(
    tmp_path: Path,
) -> None:
    """Reject stale writes but accept an identical immutable retry."""
    repository = SQLiteArtifactRepository(tmp_path / 'artifacts.sqlite3')
    artifacts = {'requirement': _artifact('requirement', 'REQ-1')}
    stored = repository.apply_revision(
        project_id='project-1',
        session_id='session-1',
        revision=1,
        expected_revision=0,
        source_verification_set_revision=_SOURCE_REVISION,
        artifacts=artifacts,
    )

    assert (
        repository.apply_revision(
            project_id='project-1',
            session_id='session-1',
            revision=1,
            expected_revision=0,
            source_verification_set_revision=_SOURCE_REVISION,
            artifacts=artifacts,
        )
        == stored
    )
    with pytest.raises(PersistenceConflictError):
        repository.apply_revision(
            project_id='project-1',
            session_id='session-1',
            revision=2,
            expected_revision=0,
            source_verification_set_revision=8,
            artifacts=artifacts,
        )
    with pytest.raises(PersistenceConflictError):
        repository.apply_revision(
            project_id='project-1',
            session_id='session-1',
            revision=1,
            expected_revision=0,
            source_verification_set_revision=_SOURCE_REVISION,
            artifacts={
                'requirement': _artifact('requirement', 'REQ-1-different'),
            },
        )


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
    repository: WorkspaceArtifactRepository,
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


def test_workspace_repository_commits_only_deterministic_managed_projections(
    tmp_path: Path,
) -> None:
    """Write all managed projections in one local commit."""
    _git_workspace(tmp_path)
    repository = WorkspaceArtifactRepository(
        tmp_path,
        SQLiteArtifactRepository(tmp_path / 'artifacts.sqlite3'),
    )

    records = repository.apply_revision(
        project_id='project-1',
        session_id='session-1',
        revision=1,
        expected_revision=0,
        source_verification_set_revision=_SOURCE_REVISION,
        artifacts=_workspace_artifacts(),
    )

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
    assert _git(tmp_path, 'show', '--format=%s', '--no-patch', commit_id) == (
        'chore: apply artifact revision 1'
    )

    head_count = len(_git(tmp_path, 'rev-list', '--all').splitlines())
    retried = repository.apply_revision(
        project_id='project-1',
        session_id='session-1',
        revision=1,
        expected_revision=0,
        source_verification_set_revision=_SOURCE_REVISION,
        artifacts=_workspace_artifacts(),
    )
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
        records = repository.apply_revision(
            project_id='project-1',
            session_id='session-1',
            revision=revision,
            expected_revision=revision - 1,
            source_verification_set_revision=_SOURCE_REVISION,
            artifacts=_workspace_artifacts(),
        )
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

    with pytest.raises(RuntimeError, match='test commit rejection'):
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


@pytest.mark.parametrize('target', ['pointer', 'projection', 'missing'])
def test_workspace_rejects_committed_pointer_and_projection_drift(
    tmp_path: Path,
    target: str,
) -> None:
    """A later managed edit cannot impersonate the artifact-writing commit."""
    _git_workspace(tmp_path)
    database = tmp_path / 'artifacts.sqlite3'
    repository = WorkspaceArtifactRepository(tmp_path, sqlite_path=database)
    records = repository.apply_revision(
        project_id='project-1',
        session_id='session-1',
        revision=1,
        expected_revision=0,
        source_verification_set_revision=_SOURCE_REVISION,
        artifacts=_workspace_artifacts(),
    )
    original_commit = records[0].commit_id
    pointer = tmp_path / '.invariant-clarification/artifacts/current.json'
    projection = (
        tmp_path / '.invariant-clarification/artifacts/revisions/1/requirement.json'
    )
    if target == 'pointer':
        path = pointer
        path.write_text(path.read_text().replace('"revision": 1', '"revision": 2'))
    else:
        path = projection
        if target == 'missing':
            path.unlink()
        else:
            path.write_text('{}\n')
    _git(tmp_path, 'add', '--', path.relative_to(tmp_path).as_posix())
    _git(tmp_path, 'commit', '--quiet', '-m', 'chore: tamper managed projection')
    fresh = WorkspaceArtifactRepository(tmp_path, sqlite_path=database)
    with pytest.raises(PersistenceConflictError):
        fresh.load_latest(project_id='project-1', session_id='session-1')
    with pytest.raises(PersistenceConflictError):
        fresh.apply_revision(
            project_id='project-1',
            session_id='session-1',
            revision=1,
            expected_revision=0,
            source_verification_set_revision=_SOURCE_REVISION,
            artifacts=_workspace_artifacts(),
        )
    assert original_commit != _git(tmp_path, 'rev-parse', 'HEAD')


def test_workspace_rejects_noncanonical_committed_line_endings(tmp_path: Path) -> None:
    """Do not restore Git metadata for LF projections committed with CRLF."""
    _git_workspace(tmp_path)
    repository = WorkspaceArtifactRepository(tmp_path)
    _apply_workspace_revision(repository)
    path = f'{_MANAGED_ARTIFACTS}/revisions/1/requirement.json'
    projection = tmp_path / path
    canonical = projection.read_bytes()
    noncanonical = canonical.replace(b'\n', b'\r\n')
    projection.write_bytes(noncanonical)
    _git(tmp_path, 'add', '--', path)
    _git(tmp_path, 'commit', '--quiet', '--amend', '--no-edit')
    assert git_bytes(tmp_path, 'show', f'HEAD:{path}') == noncanonical
    # Keep the working copy canonical without changing the commit or Git status.
    _git(tmp_path, 'update-index', '--assume-unchanged', '--', path)
    projection.write_bytes(canonical)
    assert _git(tmp_path, 'status', '--porcelain', '--', _MANAGED_ARTIFACTS) == ''

    with pytest.raises(
        PersistenceConflictError, match='committed projection content mismatch'
    ):
        repository.load_latest(project_id='project-1', session_id='session-1')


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
        repository.apply_revision(
            project_id='project-1',
            session_id='session-1',
            revision=1,
            expected_revision=0,
            source_verification_set_revision=_SOURCE_REVISION,
            artifacts=_workspace_artifacts(),
        )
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
    repository.apply_revision(
        project_id='project-1',
        session_id='session-1',
        revision=1,
        expected_revision=0,
        source_verification_set_revision=_SOURCE_REVISION,
        artifacts=_workspace_artifacts(),
    )
    managed_file = tmp_path / '.invariant-clarification/artifacts/current.json'
    managed_file.write_text('user-owned change\n')
    head = _git(tmp_path, 'rev-parse', 'HEAD')

    with pytest.raises(PersistenceConflictError, match='managed'):
        repository.apply_revision(
            project_id='project-1',
            session_id='session-1',
            revision=2,
            expected_revision=1,
            source_verification_set_revision=_SOURCE_REVISION,
            artifacts=_workspace_artifacts(),
        )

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
    artifacts = _workspace_artifacts()
    repository.apply_revision(
        project_id='project-1',
        session_id='session-1',
        revision=1,
        expected_revision=0,
        source_verification_set_revision=_SOURCE_REVISION,
        artifacts=artifacts,
    )
    head = _git(tmp_path, 'rev-parse', 'HEAD')

    with pytest.raises(PersistenceConflictError):
        repository.apply_revision(
            project_id='project-1',
            session_id='session-1',
            revision=2,
            expected_revision=0,
            source_verification_set_revision=_SOURCE_REVISION,
            artifacts=artifacts,
        )
    conflicting = dict(artifacts)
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


def test_service_restores_managed_artifacts_after_restart(tmp_path: Path) -> None:
    """Reload named G2 artifact revisions from SQLite after restart."""
    database = tmp_path / 'service.sqlite3'
    service = LocalVerificationService(database)
    opened = service.open_project()
    question_id = opened.current_question.question_id
    answered = service.apply_answer('accept', opened.session_revision, question_id)
    approved = service.approve_rule(
        'C2',
        answered.session_revision,
        'one list operation',
        'user',
        'selected duplicate-removal interpretation',
        question_id,
    )

    requirement = approved.verification_set
    authorized = service.record_prepared_checks(
        [
            {
                'check_id': 'check-1',
                'change_id': 'change-1',
                'scope': requirement.property.scope,
                'requirement_id': requirement.requirement_id,
                'revision': requirement.revision,
                'svc_ids': requirement.svc_ids,
                'passed': True,
            },
        ],
        change_id='change-1',
        basis_id='basis-1',
        expected_revision=approved.session_revision,
    )
    restarted = LocalVerificationService(database).open_project()

    assert {result.kind for result in restarted.artifact_results} >= {
        'requirement',
        'verification',
        'change',
        'decision',
        'authorization',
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


class _FailingArtifactRepository:
    """Reject managed artifact application to prove G2 remains blocked."""

    def apply_revision(self, **kwargs: object) -> tuple[ArtifactRecord, ...]:
        del kwargs
        raise RuntimeError(_ARTIFACT_FAILURE)

    def load_latest(self, **kwargs: object) -> tuple[ArtifactRecord, ...]:
        del kwargs
        return ()


def test_g2_requires_successful_artifact_operation(tmp_path: Path) -> None:
    """Do not persist authorization when managed artifacts cannot apply."""
    service = LocalVerificationService(
        tmp_path / 'service.sqlite3',
        artifact_repository=_FailingArtifactRepository(),
    )
    opened = service.open_project()
    question_id = opened.current_question.question_id
    answered = service.apply_answer('accept', opened.session_revision, question_id)

    approved = service.approve_rule(
        'C2',
        answered.session_revision,
        'one list operation',
        'user',
        'selected duplicate-removal interpretation',
        question_id,
    )
    assert approved.authorization is None
    requirement = approved.verification_set
    with pytest.raises(RuntimeError, match='artifact operation failed'):
        service.record_prepared_checks(
            [
                {
                    'check_id': 'check-1',
                    'change_id': 'change-1',
                    'scope': requirement.property.scope,
                    'requirement_id': requirement.requirement_id,
                    'revision': requirement.revision,
                    'svc_ids': requirement.svc_ids,
                    'passed': True,
                },
            ],
            change_id='change-1',
            basis_id='basis-1',
            expected_revision=approved.session_revision,
        )

    assert service.get_state().authorization is None
