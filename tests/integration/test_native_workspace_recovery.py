"""Verify rollback and exact replay across native Git and SQLite writes."""

from collections.abc import Callable
from functools import partial
from os import name as os_name
from typing import BinaryIO, Never, cast

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from sqlalchemy.exc import IntegrityError
from tests.integration import artifact_fixtures as fixtures
from tests.integration.workspace_fixtures import (
    POINTER_PATH,
    Workspace,
    reject_sqlite_write,
)

from invariant_clarification.domain.errors import PersistenceConflictError, fail
from invariant_clarification.persistence import artifacts as workspace_storage
from invariant_clarification.service import artifacts as adapter

native_workspace = fixtures.native_workspace

_PATH = fixtures.NATIVE_PATH
_BEFORE = fixtures.NATIVE_BEFORE
_AFTER = fixtures.NATIVE_AFTER
_NEW_PATH = fixtures.NEW_NATIVE_PATH
_NEW = fixtures.NEW_NATIVE_BYTES
_CHANGE_PROJECTION = fixtures.CHANGE_PROJECTION
_END_OPTIONS = fixtures.END_OPTIONS
_MODE_BITS = 0o777

_apply = fixtures.apply_native_revision
_assert_unrelated_kept = fixtures.assert_unrelated_kept
_git_file = fixtures.git_file
_load_latest = fixtures.load_latest
_reject_publication = fixtures.reject_publication


def test_native_rollback_restores_files(
    native_workspace: Workspace,
) -> None:
    """Restore replaced bytes and mode, and remove newly created files."""
    workspace = native_workspace
    base = workspace.head
    target = workspace.root / _PATH
    expected_mode = 0o640
    if os_name == 'posix':
        target.chmod(expected_mode)
    workspace.git('config', 'user.name', '')

    with pytest.raises(adapter.WorkspaceWriteRejectedError):
        _apply(
            workspace,
            (
                adapter.NativeArtifactEdit(_PATH, _BEFORE, _AFTER),
                adapter.NativeArtifactEdit(_NEW_PATH, None, _NEW),
            ),
        )

    assert workspace.head == base
    assert target.read_bytes() == _BEFORE
    if os_name == 'posix':
        assert target.stat().st_mode & _MODE_BITS == expected_mode
    assert not (workspace.root / 'openspec').exists()
    assert not (workspace.root / POINTER_PATH).exists()
    _assert_unrelated_kept(workspace)
    with pytest.raises(KeyError):
        _load_latest(workspace)


def _fail_write(write: Callable[[bytes], int], pending_bytes: bytes) -> Never:
    write(pending_bytes[:1])
    fail(OSError, 'fixture short projection write')


def test_native_apply_rolls_back_short_write(
    native_workspace: Workspace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Leave no partial immutable file if writing one projection fails."""
    workspace = native_workspace
    base = workspace.head
    projection_dir = (workspace.root / _CHANGE_PROJECTION).parent
    open_temporary = cast(Callable[..., BinaryIO], workspace_storage.NamedTemporaryFile)

    def interrupt(**options: object) -> BinaryIO:  # noqa: WPS430 - fixture-local fault
        stream = open_temporary(**options)
        if options.get('dir') == projection_dir:
            monkeypatch.setattr(stream, 'write', partial(_fail_write, stream.write))
        return stream

    monkeypatch.setattr(workspace_storage, 'NamedTemporaryFile', interrupt)
    with pytest.raises(
        adapter.WorkspaceWriteRejectedError,
        match='workspace file operation failed',
    ):
        _apply(workspace, (adapter.NativeArtifactEdit(_PATH, _BEFORE, _AFTER),))

    assert workspace.head == base
    assert not (workspace.root / _CHANGE_PROJECTION).exists()
    assert not (workspace.root / POINTER_PATH).exists()
    assert (workspace.root / _PATH).read_bytes() == _BEFORE
    _assert_unrelated_kept(workspace)


def test_native_apply_keeps_changed_file(native_workspace: Workspace) -> None:
    """Refuse to replace native bytes changed at the publication boundary."""
    workspace = native_workspace
    target = workspace.root / _PATH
    base = workspace.head
    incoming = b'user work at publication\n'

    with pytest.raises(adapter.WorkspaceWriteRejectedError):
        _apply(
            workspace,
            (adapter.NativeArtifactEdit(_PATH, _BEFORE, _AFTER),),
            before_publication=partial(target.write_bytes, incoming),
        )

    assert target.read_bytes() == incoming
    assert not (workspace.root / POINTER_PATH).exists()
    assert workspace.head == base


@SVCs('invariant-clarification:SVC_CORE_APP_0003.3c')
def test_native_replay_recovers_git_witness(
    native_workspace: Workspace,
) -> None:
    """Retry the already-published exact edit without a second native commit."""
    workspace = native_workspace
    edit = adapter.NativeArtifactEdit(_PATH, _BEFORE, _AFTER)
    with (
        reject_sqlite_write(workspace.database, 'UPDATE ON pending_workspace_writes'),
        pytest.raises(IntegrityError),
    ):
        _apply(workspace, (edit,))
    native_commit = workspace.head
    assert _git_file(workspace, f'{native_commit}:{_PATH}') == _AFTER

    with pytest.raises(PersistenceConflictError):
        _apply(
            workspace,
            (adapter.NativeArtifactEdit(_PATH, b'another approved baseline', _AFTER),),
            before_publication=_reject_publication,
            approved_edits=(edit,),
        )

    recovered = _apply(workspace, (edit,), before_publication=_reject_publication)

    assert recovered[0].commit_id == native_commit
    assert workspace.head == native_commit
    assert _load_latest(workspace) == recovered


@pytest.mark.parametrize('committed', [False, True])
def test_native_replay_and_reopen_reject_drift(
    native_workspace: Workspace,
    *,
    committed: bool,
) -> None:
    """Deny even a clean worktree if its native tree no longer matches the commit."""
    workspace = native_workspace
    edit = adapter.NativeArtifactEdit(_PATH, _BEFORE, _AFTER)
    _apply(workspace, (edit,))
    (workspace.root / _PATH).write_bytes(b'later native change\n')
    if committed:
        workspace.git(
            '--literal-pathspecs',
            'commit',
            '--quiet',
            '-m',
            'fixture: later native change',
            _END_OPTIONS,
            _PATH,
        )
    base = workspace.head

    with pytest.raises(PersistenceConflictError):
        _load_latest(workspace)
    with pytest.raises(PersistenceConflictError):
        _apply(workspace, (edit,), before_publication=_reject_publication)

    assert workspace.head == base


def test_native_apply_rolls_back_normalized_bytes(native_workspace: Workspace) -> None:
    """Reject Git line-ending normalization of approved native bytes."""
    workspace = native_workspace
    attributes = workspace.root / '.gitattributes'
    attributes.write_text('*.yml text eol=lf\n')
    base = workspace.head

    with pytest.raises(
        adapter.WorkspaceWriteRejectedError,
        match='staged native artifact content mismatch',
    ):
        _apply(workspace, (adapter.NativeArtifactEdit(_PATH, _BEFORE, _AFTER),))

    assert workspace.head == base
    assert _git_file(workspace, f':{_PATH}') == _BEFORE
    assert (workspace.root / _PATH).read_bytes() == _BEFORE
    assert not (workspace.root / POINTER_PATH).exists()
    assert not (workspace.root / _CHANGE_PROJECTION).exists()
    _assert_unrelated_kept(workspace)
