"""Verify exact native workspace publication and read-only evidence."""

from collections.abc import Mapping
from functools import partial
from hashlib import sha256

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.integration import artifact_fixtures as fixtures
from tests.integration.workspace_fixtures import POINTER_PATH, Workspace

from invariant_clarification.domain.errors import PersistenceConflictError
from invariant_clarification.service.artifacts import (
    NativeArtifactEdit,
    native_file_metadata,
)

native_workspace = fixtures.native_workspace

_PATH = fixtures.NATIVE_PATH
_BEFORE = fixtures.NATIVE_BEFORE
_AFTER = fixtures.NATIVE_AFTER
_NEW_PATH = fixtures.NEW_NATIVE_PATH
_NEW = fixtures.NEW_NATIVE_BYTES
_CHANGE_PROJECTION = fixtures.CHANGE_PROJECTION
_END_OPTIONS = fixtures.END_OPTIONS

_apply = fixtures.apply_native_revision
_assert_unrelated_kept = fixtures.assert_unrelated_kept
_git_file = fixtures.git_file
_load_latest = fixtures.load_latest
_reject_publication = fixtures.reject_publication

_QA_PATH = 'approved-qa.md'
_QA_BODY = b'Approved QA evidence\n'


def _observe_baseline(workspace: Workspace, head: str) -> None:
    assert workspace.head == head
    assert (workspace.root / _PATH).read_bytes() == _BEFORE
    assert not (workspace.root / 'openspec').exists()
    assert not (workspace.root / POINTER_PATH).exists()


@SVCs('invariant-clarification:SVC_CORE_APP_0003.3')
def test_native_commit_scope(  # noqa: WPS218 - one Git/SQLite publication oracle
    native_workspace: Workspace,
) -> None:
    """Commit exact changed bytes and no literal lookalikes or user index entries."""
    base = native_workspace.head

    edits = (
        NativeArtifactEdit(_PATH, _BEFORE, _AFTER),
        NativeArtifactEdit(_NEW_PATH, None, _NEW),
    )
    metadata = {'native_files': native_file_metadata(edits)}
    records = _apply(
        native_workspace,
        edits,
        before_publication=partial(_observe_baseline, native_workspace, base),
        change_payload=metadata,
    )
    commit = native_workspace.head

    assert native_workspace.git('rev-parse', 'HEAD^') == base
    assert set(native_workspace.changed_paths(commit)) == {
        _PATH,
        _NEW_PATH,
        POINTER_PATH.as_posix(),
        _CHANGE_PROJECTION,
    }
    assert records[0].commit_id == commit
    assert set(records[0].changed_paths) == set(native_workspace.changed_paths(commit))
    assert _git_file(native_workspace, f'{commit}:{_PATH}') == _AFTER
    assert _git_file(native_workspace, f'{commit}:{_NEW_PATH}') == _NEW
    assert records[0].payload == {
        'native_files_format': 'sha256-v1',
        'native_files': {
            _PATH: {
                'before_sha256': sha256(_BEFORE).hexdigest(),
                'after_sha256': sha256(_AFTER).hexdigest(),
            },
            _NEW_PATH: {
                'before_sha256': None,
                'after_sha256': sha256(_NEW).hexdigest(),
            },
        },
    }
    _assert_unrelated_kept(native_workspace)
    assert _apply(native_workspace, edits, change_payload=metadata) == records
    assert native_workspace.head == commit
    assert _load_latest(native_workspace) == records


def test_native_publication_detaches_input(native_workspace: Workspace) -> None:
    """Keep SQLite and Git bound to the same payload if the source changes."""
    entries = [{'check_id': 'approved'}]
    records = _apply(
        native_workspace,
        (NativeArtifactEdit(_PATH, _BEFORE, _AFTER),),
        before_publication=partial(entries.append, {'check_id': 'later'}),
        change_payload={'checks': entries},
    )

    assert records[0].payload['checks'] == [{'check_id': 'approved'}]
    assert _load_latest(native_workspace) == records


@SVCs('invariant-clarification:SVC_CORE_APP_0003.3')
def test_native_binds_unchanged_qa(  # noqa: WPS210, WPS218 - one commit then drift
    native_workspace: Workspace,
) -> None:
    """Keep approved QA untouched while rejecting later drift in its exact bytes."""
    workspace = native_workspace
    qa = workspace.root / _QA_PATH
    qa.write_bytes(_QA_BODY)
    workspace.git('add', _END_OPTIONS, _QA_PATH)
    workspace.git(
        'commit', '--quiet', '-m', 'fixture: approved QA', _END_OPTIONS, _QA_PATH
    )
    before_stat = qa.stat()
    edits = (
        NativeArtifactEdit(_PATH, _BEFORE, _AFTER),
        NativeArtifactEdit(_QA_PATH, _QA_BODY, _QA_BODY),
    )

    records = _apply(workspace, edits)

    commit = workspace.head
    assert _QA_PATH not in records[0].changed_paths
    assert _QA_PATH not in workspace.changed_paths(commit)
    assert _git_file(workspace, f'{commit}:{_PATH}') == _AFTER
    assert _git_file(workspace, f'{commit}:{_QA_PATH}') == _QA_BODY
    assert qa.stat().st_ino == before_stat.st_ino
    assert qa.stat().st_mtime_ns == before_stat.st_mtime_ns
    digests = records[0].payload['native_files']
    assert isinstance(digests, Mapping)
    expected = sha256(_QA_BODY).hexdigest()
    assert digests[_QA_PATH] == {'before_sha256': expected, 'after_sha256': expected}
    _assert_unrelated_kept(workspace)
    assert _load_latest(workspace) == records

    workspace.git('update-index', '--assume-unchanged', _END_OPTIONS, _QA_PATH)
    qa.write_bytes(b'Changed QA evidence\n')
    with pytest.raises(PersistenceConflictError, match='native artifact commit bytes'):
        _load_latest(workspace)
    with pytest.raises(PersistenceConflictError, match='native artifact commit bytes'):
        _apply(workspace, edits, before_publication=_reject_publication)

    assert workspace.head == commit
