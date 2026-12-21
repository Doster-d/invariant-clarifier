"""Verify native destinations and exact preflight baselines."""

import os
from stat import S_IMODE, S_IWUSR

import pytest
from tests.integration import artifact_fixtures as fixtures
from tests.integration.workspace_fixtures import POINTER_PATH, Workspace
from tests.integration.workspace_git import git_environment

from invariant_clarification.domain.errors import PersistenceConflictError
from invariant_clarification.persistence.workspace._git import run_git
from invariant_clarification.service.artifacts import NativeArtifactEdit

native_workspace = fixtures.native_workspace

_PATH = fixtures.NATIVE_PATH
_BEFORE = fixtures.NATIVE_BEFORE
_AFTER = fixtures.NATIVE_AFTER
_NEW = fixtures.NEW_NATIVE_BYTES
_END_OPTIONS = fixtures.END_OPTIONS
_EDIT = NativeArtifactEdit(_PATH, _BEFORE, _AFTER)

_apply = fixtures.apply_native_revision
_git_file = fixtures.git_file
_reject_publication = fixtures.reject_publication


def _assert_unpublished(workspace: Workspace, base: str) -> None:
    assert workspace.head == base
    assert not (workspace.root / POINTER_PATH).exists()


class TestNativeDestinations:
    """Reject edits outside the workspace's native regular files."""

    def test_native_apply_rejects_overlap(self, native_workspace: Workspace) -> None:
        """Refuse both a file and an edit beneath that file in one operation."""
        workspace = native_workspace
        base = workspace.head
        with pytest.raises(PersistenceConflictError):
            _apply(
                workspace,
                (_EDIT, NativeArtifactEdit(f'{_PATH}/nested', None, _NEW)),
                before_publication=_reject_publication,
            )
        _assert_unpublished(workspace, base)
        assert (workspace.root / _PATH).read_bytes() == _BEFORE

    @pytest.mark.parametrize(
        'path',
        [
            'reqstool/../notes.txt',
            'reqstool//new.yml',
            '/requirements.yml',
            '.git/description',
            'reqstool/.gitattributes',
            POINTER_PATH.as_posix(),
            'reqstool/link/spec.md',
        ],
    )
    def test_native_apply_rejects_unowned_paths(
        self, native_workspace: Workspace, path: str
    ) -> None:
        """Reject invalid workspace destinations without writing their target."""
        workspace = native_workspace
        outside = workspace.root.parent / 'outside'
        outside.mkdir()
        (workspace.root / 'reqstool/link').symlink_to(outside, target_is_directory=True)
        base = workspace.head

        with pytest.raises(PersistenceConflictError):
            _apply(
                workspace,
                (NativeArtifactEdit(path, None, _NEW),),
                before_publication=_reject_publication,
            )

        assert not list(outside.iterdir())
        _assert_unpublished(workspace, base)

    @pytest.mark.parametrize(
        ('path', 'message'),
        [
            ('foreign', 'native target is not a regular file'),
            ('foreign/spec.md', 'native file is in a nested Git worktree'),
        ],
        ids=['directory', 'nested-worktree'],
    )
    def test_native_apply_preserves_nested_repository(
        self, native_workspace: Workspace, path: str, message: str
    ) -> None:
        """Never overwrite a directory or create files inside another worktree."""
        workspace = native_workspace
        nested = workspace.root / 'foreign'
        workspace.git('init', '--quiet', '--template=', str(nested))
        base = workspace.head

        with pytest.raises(PersistenceConflictError, match=message):
            _apply(
                workspace,
                (NativeArtifactEdit(path, None, _NEW),),
                before_publication=_reject_publication,
            )

        assert set(nested.iterdir()) == {nested / '.git'}
        _assert_unpublished(workspace, base)

    def test_native_apply_reserves_sqlite_sidecar(
        self, native_workspace: Workspace
    ) -> None:
        """Keep local workspace state out of the native file write scope."""
        database = native_workspace.root / 'state.sqlite3'
        native_workspace.database.replace(database)
        workspace = Workspace(native_workspace.root, database)
        base = workspace.head

        with pytest.raises(PersistenceConflictError, match='SQLite workspace state'):
            _apply(
                workspace,
                (NativeArtifactEdit('state.sqlite3-journal', None, _NEW),),
                before_publication=_reject_publication,
            )

        assert workspace.head == base
        assert not (workspace.root / 'state.sqlite3-journal').exists()


class TestNativeBaselines:
    """Require readable worktree bytes and unambiguous Git entries."""

    def test_native_apply_rejects_tracked_parent(
        self, native_workspace: Workspace
    ) -> None:
        """Do not publish an addition that would replace an unapproved tracked file."""
        workspace = native_workspace
        (workspace.root / _PATH).unlink()
        workspace.git('--literal-pathspecs', 'add', _END_OPTIONS, _PATH)
        base = workspace.head
        with pytest.raises(PersistenceConflictError):
            _apply(
                workspace,
                (NativeArtifactEdit(f'{_PATH}/nested', None, _NEW),),
                before_publication=_reject_publication,
            )
        assert workspace.head == base
        assert not (workspace.root / _PATH).exists()
        assert (
            workspace.git('diff', '--cached', '--diff-filter=D', '--name-only') == _PATH
        )

    @pytest.mark.parametrize('dirty_state', ['index', 'worktree', 'approved_bytes'])
    def test_native_apply_requires_clean_baseline(  # noqa: WPS210 - snapshots both layers
        self, native_workspace: Workspace, dirty_state: str
    ) -> None:
        """A matching worktree alone cannot replace index and baseline checks."""
        workspace = native_workspace
        target = workspace.root / _PATH
        dirty_bytes = b'user native work\n'
        before = _BEFORE
        if dirty_state == 'index':
            target.write_bytes(dirty_bytes)
            workspace.git('--literal-pathspecs', 'add', _END_OPTIONS, _PATH)
            target.write_bytes(_BEFORE)
        elif dirty_state == 'worktree':
            workspace.git('update-index', '--assume-unchanged', '--', _PATH)
            target.write_bytes(dirty_bytes)
        else:
            before = dirty_bytes
        original_index = _git_file(workspace, f':{_PATH}')
        original_file = target.read_bytes()
        base = workspace.head

        with pytest.raises(PersistenceConflictError):
            _apply(
                workspace,
                (NativeArtifactEdit(_PATH, before, _AFTER),),
                before_publication=_reject_publication,
            )

        assert target.read_bytes() == original_file
        assert _git_file(workspace, f':{_PATH}') == original_index
        _assert_unpublished(workspace, base)

    def test_native_apply_requires_readable_baseline(
        self, native_workspace: Workspace
    ) -> None:
        """Propagate denied reads instead of treating an unreadable file as missing."""
        workspace = native_workspace
        target = workspace.root / _PATH
        mode = S_IMODE(target.stat().st_mode)
        base = workspace.head
        target.chmod(S_IWUSR)
        if os.access(target, os.R_OK):
            pytest.skip('current user can read files regardless of their mode')
        with pytest.raises(PermissionError) as denied:
            _apply(workspace, (_EDIT,), before_publication=_reject_publication)
        assert denied.value.filename == str(target)
        target.chmod(mode)

        _assert_unpublished(workspace, base)
        assert target.read_bytes() == _BEFORE
        assert _apply(workspace, (_EDIT,))[0].commit_id == workspace.head
        assert target.read_bytes() == _AFTER

    def test_native_apply_rejects_tracked_symlink(
        self, native_workspace: Workspace
    ) -> None:
        """An absent worktree entry does not authorize replacing a tracked symlink."""
        workspace = native_workspace
        link = workspace.root / 'native-link'
        link.symlink_to(_PATH)
        workspace.git('add', _END_OPTIONS, link.name)
        workspace.git('commit', '--quiet', '-m', 'fixture: tracked link', link.name)
        link.unlink()
        base = workspace.head

        with pytest.raises(PersistenceConflictError, match='not a single regular file'):
            _apply(
                workspace,
                (NativeArtifactEdit(link.name, None, _NEW),),
                before_publication=_reject_publication,
            )

        _assert_unpublished(workspace, base)
        assert not link.exists()
        assert _git_file(workspace, f':{link.name}') == _PATH.encode()

    def test_native_apply_rejects_unmerged_index(
        self, native_workspace: Workspace
    ) -> None:
        """Do not accept an unmerged entry even when its blob equals the approval."""
        workspace = native_workspace
        base = workspace.head
        blob = workspace.git('rev-parse', f'HEAD:{_PATH}')
        index_entries = f'0 {blob}\t{_PATH}\n100644 {blob} 1\t{_PATH}\n'
        run_git(
            ('git', '-C', str(workspace.root), 'update-index', '--index-info'),
            stdin=index_entries.encode(),
            environment=git_environment(),
            allow_missing=False,
            commits=False,
        )

        with pytest.raises(PersistenceConflictError, match='invalid native Git index'):
            _apply(workspace, (_EDIT,), before_publication=_reject_publication)

        _assert_unpublished(workspace, base)
        assert (workspace.root / _PATH).read_bytes() == _BEFORE
        assert workspace.git('ls-files', '--unmerged') == f'100644 {blob} 1\t{_PATH}'
