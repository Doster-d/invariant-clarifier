"""Verify native Git policy before status, staging, or publication."""

import subprocess
from functools import partial
from os import name as os_name
from os import pathsep
from shutil import which
from stat import S_IRWXU

import pytest
from tests.integration import artifact_fixtures as fixtures
from tests.integration.workspace_fixtures import (
    NOTES_FILE,
    POINTER_PATH,
    WORKTREE_NOTES,
    Workspace,
)

from invariant_clarification.domain.errors import PersistenceConflictError
from invariant_clarification.service import artifacts as adapter
from invariant_clarification.service.artifacts import NativeArtifactEdit

native_workspace = fixtures.native_workspace

_PATH = fixtures.NATIVE_PATH
_BEFORE = fixtures.NATIVE_BEFORE
_AFTER = fixtures.NATIVE_AFTER
_CHANGE_PROJECTION = fixtures.CHANGE_PROJECTION
_NEW_PATH = fixtures.NEW_NATIVE_PATH
_NEW = fixtures.NEW_NATIVE_BYTES
_CONFIG = 'config'
_GIT_ENABLED = 'true'
_CLEAN_FILTER_DIAGNOSTIC = 'Git clean filters'
_EDITS = (NativeArtifactEdit(_PATH, _BEFORE, _AFTER),)
_POSIX_GIT_WRAPPER = pytest.mark.skipif(
    os_name != 'posix', reason='the disposable Git wrapper requires POSIX execution'
)

_apply = fixtures.apply_native_revision
_assert_unrelated_kept = fixtures.assert_unrelated_kept
_git_file = fixtures.git_file
_load_latest = fixtures.load_latest
_reject_publication = fixtures.reject_publication


class TestNativeWritePolicy:
    """Guard exact publication without rejecting unrelated signing settings."""

    @pytest.mark.parametrize('hook_name', ['pre-commit', 'pre-auto-gc'])
    def test_native_apply_rejects_configured_hook(
        self,
        native_workspace: Workspace,
        hook_name: str,
    ) -> None:
        """Do not let a successful formatter hook publish altered native bytes."""
        workspace = native_workspace
        workspace.git(_CONFIG, 'core.hooksPath', 'hooks')
        (workspace.root / 'hooks').mkdir()
        hook = workspace.root / 'hooks' / hook_name
        hook.write_text(f'#!/bin/sh\necho formatted > "{_PATH}"\n')
        hook.chmod(S_IRWXU)
        base = workspace.head

        with pytest.raises(PersistenceConflictError, match=f'Git hook {hook_name}'):
            _apply(workspace, _EDITS)

        assert workspace.head == base
        assert (workspace.root / _PATH).read_bytes() == _BEFORE
        assert not (workspace.root / POINTER_PATH).exists()
        _assert_unrelated_kept(workspace)

    def test_native_apply_rejects_hook_command(
        self, native_workspace: Workspace
    ) -> None:
        """Refuse configured hook commands even without an executable hook file."""
        workspace = native_workspace
        workspace.git(_CONFIG, 'hook.fixture.command', _GIT_ENABLED)
        base = workspace.head

        with pytest.raises(PersistenceConflictError, match='configured Git hooks'):
            _apply(workspace, _EDITS, before_publication=_reject_publication)

        assert workspace.head == base
        assert not (workspace.root / POINTER_PATH).exists()
        workspace.git(_CONFIG, '--unset', 'hook.fixture.command')
        assert _apply(workspace, _EDITS)[0].commit_id == workspace.head

    def test_native_apply_rejects_custom_clean_filter(
        self, native_workspace: Workspace
    ) -> None:
        """Permit no configured content transform after the exact bytes check."""
        workspace = native_workspace
        (workspace.root / '.gitattributes').write_text('*.yml filter=fixture\n')
        base = workspace.head

        with pytest.raises(PersistenceConflictError, match=_CLEAN_FILTER_DIAGNOSTIC):
            _apply(workspace, _EDITS, before_publication=_reject_publication)

        assert workspace.head == base
        assert not (workspace.root / POINTER_PATH).exists()

    def test_native_rejects_unrelated_clean_filter(
        self, native_workspace: Workspace
    ) -> None:
        """Prevent Git from running a clean filter during full-index refresh."""
        workspace = native_workspace
        (workspace.root / '.gitattributes').write_text(f'{NOTES_FILE} filter=fixture\n')
        _configure_observable_filter(workspace)
        index = workspace.root / '.git/index'
        original_index = index.read_bytes()
        base = workspace.head

        with pytest.raises(PersistenceConflictError, match=_CLEAN_FILTER_DIAGNOSTIC):
            _apply(workspace, _EDITS)

        assert not (workspace.root / 'filter-ran').exists()
        assert workspace.head == base
        assert index.read_bytes() == original_index
        assert (workspace.root / NOTES_FILE).read_bytes() == WORKTREE_NOTES

    def test_native_commit_preserves_signing(self, native_workspace: Workspace) -> None:
        """Read Git metadata safely without disabling commit signing."""
        workspace = native_workspace
        _configure_ssh_signing(workspace)
        records = _apply(workspace, _EDITS)

        assert records[0].commit_id == workspace.head
        workspace.git('verify-commit', workspace.head)
        assert (
            _apply(workspace, _EDITS, before_publication=_reject_publication) == records
        )
        assert _load_latest(workspace) == records

    @_POSIX_GIT_WRAPPER
    def test_native_apply_rejects_malformed_tree(
        self, native_workspace: Workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Do not accept inconsistent object types from the Git command boundary."""
        workspace = native_workspace
        base = workspace.head
        with monkeypatch.context() as environment:
            _override_git(
                workspace,
                environment,
                'if [ "$4" = ls-tree ] && [ "$5" = -z ]; then\n'
                '  root=$2\n'
                '  shift 4\n'
                '  exec "$FIXTURE_GIT" -C "$root" --literal-pathspecs ls-tree '
                '--format="%(objectmode) tree %(objectname)%x09%(path)" "$@"\n'
                'fi\n',
            )
            with pytest.raises(
                PersistenceConflictError, match='invalid native Git tree'
            ):
                _apply(workspace, _EDITS, before_publication=_reject_publication)

        assert workspace.head == base
        assert (workspace.root / _PATH).read_bytes() == _BEFORE
        assert not (workspace.root / POINTER_PATH).exists()
        assert _apply(workspace, _EDITS)[0].commit_id == workspace.head


class TestNativeStatusPolicy:
    """Block unsafe configuration before a native Git status refresh."""

    @pytest.mark.parametrize('operation', ['base', 'replay', 'reopen'])
    def test_native_reads_block_projection_filter(
        self,
        native_workspace: Workspace,
        operation: str,
    ) -> None:
        """Reject filters on tracked projections before status can execute them."""
        workspace = native_workspace
        _apply(workspace, _EDITS)
        (workspace.root / '.gitattributes').write_text(
            f'{_CHANGE_PROJECTION} filter=fixture\n'
        )
        (workspace.root / _CHANGE_PROJECTION).write_text('dirty projection\n')
        _configure_observable_filter(workspace)
        repository = adapter.WorkspaceArtifactRepository(
            workspace.root,
            sqlite_path=workspace.database,
        )
        reads = {
            'base': partial(repository.workspace_head, native=True),
            'replay': partial(
                _apply, workspace, _EDITS, before_publication=_reject_publication
            ),
            'reopen': partial(_load_latest, workspace),
        }

        with pytest.raises(PersistenceConflictError, match=_CLEAN_FILTER_DIAGNOSTIC):
            reads[operation]()

        assert not (workspace.root / 'filter-ran').exists()

    @_POSIX_GIT_WRAPPER
    @pytest.mark.parametrize(
        ('diagnostic', 'error_type', 'message'),
        [
            (
                "error: unknown option `source=HEAD'",
                PersistenceConflictError,
                'Git with check-attr --source support',
            ),
            (
                'error: No attribute specified\nwarning: private repository data',
                RuntimeError,
                '^Git workspace operation failed$',
            ),
        ],
    )
    def test_native_base_classifies_source_failure(
        self,
        workspace: Workspace,
        monkeypatch: pytest.MonkeyPatch,
        diagnostic: str,
        error_type: type[RuntimeError],
        message: str,
    ) -> None:
        """Distinguish unsupported Git from other failures before native status."""
        _override_git(
            workspace,
            monkeypatch,
            'for argument do\n'
            '  if [ "$argument" = --source=HEAD ]; then\n'
            '    printf "%s" "$FIXTURE_GIT_ERROR" >&2\n'
            '    exit 129\n'
            '  fi\n'
            'done\n',
        )
        monkeypatch.setenv('FIXTURE_GIT_ERROR', diagnostic)
        repository = adapter.WorkspaceArtifactRepository(workspace.root)

        assert repository.workspace_head() == workspace.head
        with pytest.raises(error_type, match=message):
            repository.workspace_head(native=True)

    @pytest.mark.parametrize('monitor_kind', ['external', 'builtin'])
    def test_native_base_rejects_external_monitor(
        self, native_workspace: Workspace, monitor_kind: str
    ) -> None:
        """Do not use a configured monitor while capturing the exact native base."""
        workspace = native_workspace
        monitor = workspace.root / 'fixture-monitor'
        monitor.write_text('#!/bin/sh\necho ran > monitor-ran\n')
        monitor.chmod(S_IRWXU)
        setting = str(monitor) if monitor_kind == 'external' else _GIT_ENABLED
        workspace.git(_CONFIG, 'core.fsmonitor', setting)
        repository = adapter.WorkspaceArtifactRepository(
            workspace.root,
            sqlite_path=workspace.database,
        )

        with pytest.raises(PersistenceConflictError, match='Git fsmonitor'):
            repository.workspace_head(native=True)

        assert not (workspace.root / 'monitor-ran').exists()
        workspace.git(_CONFIG, 'core.fsmonitor', 'false')
        assert repository.workspace_head(native=True) == workspace.head

    @pytest.mark.parametrize('name', ['unset', 'unspecified'])
    def test_native_base_rejects_ambiguous_driver(
        self, native_workspace: Workspace, name: str
    ) -> None:
        """Do not confuse a real filter driver with an absent Git attribute."""
        workspace = native_workspace
        config = f'filter.{name}.clean'
        workspace.git(_CONFIG, config, 'cat')
        repository = adapter.WorkspaceArtifactRepository(workspace.root)

        with pytest.raises(PersistenceConflictError, match=_CLEAN_FILTER_DIAGNOSTIC):
            repository.workspace_head(native=True)

        workspace.git(_CONFIG, '--unset', config)
        assert repository.workspace_head(native=True) == workspace.head


@_POSIX_GIT_WRAPPER
def test_native_rollback_keeps_concurrent_save(
    native_workspace: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep an editor's later save while rolling back the remaining write."""
    workspace = native_workspace
    base = workspace.head
    workspace.git(_CONFIG, 'user.name', '')
    _override_git(
        workspace,
        monkeypatch,
        'for argument do\n'
        '  if [ "$argument" = commit ]; then\n'
        '    echo "editor save" > "$FIXTURE_TARGET"\n'
        '    break\n'
        '  fi\n'
        'done\n',
    )
    monkeypatch.setenv('FIXTURE_TARGET', str(workspace.root / _PATH))

    with pytest.raises(PersistenceConflictError, match='native artifact baseline'):
        _apply(
            workspace,
            (*_EDITS, NativeArtifactEdit(_NEW_PATH, None, _NEW)),
        )

    assert workspace.head == base
    assert _git_file(workspace, f':{_PATH}') == _BEFORE
    assert (workspace.root / _PATH).read_bytes() == b'editor save\n'
    assert not (workspace.root / 'openspec').exists()
    assert not (workspace.root / POINTER_PATH).exists()
    _assert_unrelated_kept(workspace)


def _override_git(
    workspace: Workspace, monkeypatch: pytest.MonkeyPatch, script: str
) -> None:
    executable = which('git')
    assert executable is not None
    wrapper = workspace.root.parent / 'git'
    wrapper.write_text(
        f'#!/bin/sh\n{script}exec "$FIXTURE_GIT" "$@"\n', encoding='utf-8'
    )
    wrapper.chmod(S_IRWXU)
    monkeypatch.setenv('FIXTURE_GIT', executable)
    monkeypatch.setenv('PATH', str(wrapper.parent), prepend=pathsep)


def _configure_observable_filter(workspace: Workspace) -> None:
    script = workspace.root / '.git/fixture-filter'
    script.write_text('#!/bin/sh\necho ran > filter-ran\ncat\n')
    script.chmod(S_IRWXU)
    workspace.git(_CONFIG, 'filter.fixture.clean', './.git/fixture-filter')


def _configure_ssh_signing(workspace: Workspace) -> None:
    keygen = which('ssh-keygen')
    if keygen is None:
        pytest.skip('OpenSSH is required for the signed-commit fixture')
    key = workspace.root.parent / 'fixture-signing'
    subprocess.run(  # noqa: S603
        [keygen, '-q', '-t', 'ed25519', '-N', '', '-f', str(key)],
        check=True,
    )
    signers = key.with_name('fixture-signers')
    signers.write_bytes(
        b' '.join((b'fixture@example.invalid', key.with_suffix('.pub').read_bytes()))
    )
    for option, setting in {
        'gpg.format': 'ssh',
        'user.signingkey': str(key),
        'gpg.ssh.allowedSignersFile': str(signers),
        'commit.gpgsign': _GIT_ENABLED,
        'log.showSignature': _GIT_ENABLED,
    }.items():
        workspace.git(_CONFIG, option, setting)
