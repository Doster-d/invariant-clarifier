"""Prove the native artifact boundary using disposable Git and SQLite state."""

# One integration module keeps the publication and recovery scenarios together.
# flake8: noqa: WPS202
import subprocess
from collections.abc import Callable, Mapping, Sequence
from functools import partial
from hashlib import sha256
from shutil import which
from stat import S_IRWXU
from typing import BinaryIO, Never, cast

import pytest
from sqlalchemy.exc import IntegrityError
from tests.integration.workspace_fixtures import (
    NOTES_FILE,
    POINTER_PATH,
    STAGED_NOTES,
    WORKTREE_NOTES,
    Workspace,
    reject_sqlite_write,
)
from tests.integration.workspace_git import git_bytes
from tests.unit.fixtures import make_candidates, make_property, make_session

from invariant_clarification.domain.errors import PersistenceConflictError, fail
from invariant_clarification.persistence.sqlite import (
    SessionStore,
    WorkspaceWriteJournal,
)
from invariant_clarification.service import artifacts as adapter
from invariant_clarification.service.artifacts import (
    NativeArtifactEdit,
    native_file_metadata,
)

_PATH = 'reqstool/requirements[local].yml'
_SIBLING = 'reqstool/requirementsl.yml'
_NEW_PATH = 'openspec/specs/new/spec.md'
_BEFORE = b'private baseline\n'
_AFTER = b'private replacement\xff\r\n'
_NEW = b'private native spec\n'
_CHANGE_PROJECTION = '.invariant-clarification/artifacts/revisions/1/change.json'
_END_OPTIONS = '--'
_QA_PATH = 'approved-qa.md'
_QA_BODY = b'Approved QA evidence\n'


@pytest.fixture
def native_workspace(workspace: Workspace) -> Workspace:
    """Commit a native baseline and leave a pathspec lookalike modified."""
    (workspace.root / 'reqstool').mkdir()
    (workspace.root / _PATH).write_bytes(_BEFORE)
    (workspace.root / _SIBLING).write_bytes(b'sibling baseline\n')
    workspace.git('add', _END_OPTIONS, 'reqstool')
    workspace.git(
        'commit', '--quiet', '-m', 'fixture: native baseline', _END_OPTIONS, 'reqstool'
    )
    (workspace.root / _SIBLING).write_bytes(b'unrelated local work\n')
    SessionStore(workspace.database).save(
        make_session(make_property(), make_candidates())
    )
    return workspace


def _apply(
    workspace: Workspace,
    edits: Sequence[NativeArtifactEdit],
    *,
    before_publication: Callable[[], object] | None = None,
    change_payload: Mapping[str, object] | None = None,
    approved_edits: Sequence[NativeArtifactEdit] | None = None,
) -> tuple[adapter.ArtifactRecord, ...]:
    session = make_session(make_property(), make_candidates())
    journal = WorkspaceWriteJournal(workspace.database)
    payload = change_payload or {}
    intent = journal.begin(
        session,
        {
            'native_preparation': {
                'native_files': _journal_files(approved_edits or edits)
            }
        },
        source_revision=session.revision,
        base=(0, workspace.head),
    )
    assert intent.operation_id is not None
    claim = partial(journal.start_publication, session.session_id, intent.operation_id)

    return adapter.WorkspaceArtifactRepository(
        workspace.root,
        sqlite_path=workspace.database,
    ).apply_revision(
        project_id=session.project_id,
        session_id=session.session_id,
        revision=1,
        expected_revision=0,
        source_verification_set_revision=1,
        artifacts={
            'change': {
                'artifact_id': 'change-1',
                'status': 'prepared',
                'payload': payload,
            },
        },
        recovery=intent,
        start_publication=partial(_publish, claim, before_publication),
        bind_commit=partial(journal.bind_commit, session.session_id),
        native_edits=edits,
    )


def _journal_files(
    edits: Sequence[NativeArtifactEdit],
) -> Mapping[str, object]:
    try:
        return native_file_metadata(edits)
    except PersistenceConflictError:
        # Invalid edit fixtures still enter the adapter with a real reserved intent.
        return {}


def _publish(
    claim: Callable[[], None],
    observe: Callable[[], object] | None,
) -> None:
    if observe is not None:
        observe()
    claim()


def _observe_baseline(workspace: Workspace, head: str) -> None:
    assert workspace.head == head
    assert (workspace.root / _PATH).read_bytes() == _BEFORE
    assert not (workspace.root / 'openspec').exists()
    assert not (workspace.root / POINTER_PATH).exists()


def test_native_commit_scope(  # noqa: WPS218 - one Git/SQLite publication oracle
    native_workspace: Workspace,
) -> None:
    """Commit exact changed bytes and no literal lookalikes or user index entries."""
    workspace = native_workspace
    base = workspace.head

    baseline = partial(_observe_baseline, workspace, base)

    edits = (
        NativeArtifactEdit(_PATH, _BEFORE, _AFTER),
        NativeArtifactEdit(_NEW_PATH, None, _NEW),
    )
    metadata = {'native_files': native_file_metadata(edits)}
    records = _apply(
        workspace,
        edits,
        before_publication=baseline,
        change_payload=metadata,
    )
    commit = workspace.head

    assert workspace.git('rev-parse', 'HEAD^') == base
    assert set(workspace.changed_paths(commit)) == {
        _PATH,
        _NEW_PATH,
        POINTER_PATH.as_posix(),
        _CHANGE_PROJECTION,
    }
    assert records[0].commit_id == commit
    assert set(records[0].changed_paths) == set(workspace.changed_paths(commit))
    assert _git_file(workspace, f'{commit}:{_PATH}') == _AFTER
    assert _git_file(workspace, f'{commit}:{_NEW_PATH}') == _NEW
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
    _assert_unrelated_kept(workspace)
    assert _apply(workspace, edits, change_payload=metadata) == records
    assert workspace.head == commit
    assert _load_latest(workspace) == records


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
    assert isinstance(digests, dict)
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


def _git_file(workspace: Workspace, selector: str) -> bytes:
    return git_bytes(workspace.root, 'show', selector)


def _assert_unrelated_kept(workspace: Workspace) -> None:
    assert workspace.git('diff', '--cached', '--name-only') == NOTES_FILE
    assert _git_file(workspace, f':{NOTES_FILE}') == STAGED_NOTES
    assert (workspace.root / NOTES_FILE).read_bytes() == WORKTREE_NOTES
    assert (workspace.root / _SIBLING).read_bytes() == b'unrelated local work\n'


def _load_latest(workspace: Workspace) -> tuple[adapter.ArtifactRecord, ...]:
    session = make_session(make_property(), make_candidates())
    return adapter.WorkspaceArtifactRepository(
        workspace.root,
        sqlite_path=workspace.database,
    ).load_latest(project_id=session.project_id, session_id=session.session_id)


def _reject_publication() -> None:
    pytest.fail('rejected edit reached publication')


def test_native_apply_rejects_overlap(
    native_workspace: Workspace,
) -> None:
    """Refuse both a file and an edit beneath that file in one operation."""
    workspace = native_workspace
    base = workspace.head
    with pytest.raises(PersistenceConflictError):
        _apply(
            workspace,
            (
                NativeArtifactEdit(_PATH, _BEFORE, _AFTER),
                NativeArtifactEdit(f'{_PATH}/nested', None, _NEW),
            ),
            before_publication=_reject_publication,
        )
    assert workspace.head == base
    assert not (workspace.root / POINTER_PATH).exists()
    assert (workspace.root / _PATH).read_bytes() == _BEFORE


def test_native_apply_rejects_tracked_parent(
    native_workspace: Workspace,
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
    assert workspace.git('diff', '--cached', '--diff-filter=D', '--name-only') == _PATH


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
    native_workspace: Workspace,
    path: str,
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
    assert not (workspace.root / POINTER_PATH).exists()
    assert workspace.head == base


@pytest.mark.parametrize('dirty_state', ['index', 'worktree', 'approved_bytes'])
def test_native_apply_requires_clean_baseline(  # noqa: WPS210 - snapshots both layers
    native_workspace: Workspace,
    dirty_state: str,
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
    assert not (workspace.root / POINTER_PATH).exists()
    assert workspace.head == base


def test_native_rollback_restores_files(
    native_workspace: Workspace,
) -> None:
    """Restore replaced bytes and remove created native files on commit rejection."""
    workspace = native_workspace
    base = workspace.head
    workspace.git('config', 'user.name', '')

    with pytest.raises(adapter.WorkspaceWriteRejectedError):
        _apply(
            workspace,
            (
                NativeArtifactEdit(_PATH, _BEFORE, _AFTER),
                NativeArtifactEdit(_NEW_PATH, None, _NEW),
            ),
        )

    assert workspace.head == base
    assert (workspace.root / _PATH).read_bytes() == _BEFORE
    assert not (workspace.root / 'openspec').exists()
    assert not (workspace.root / POINTER_PATH).exists()
    _assert_unrelated_kept(workspace)
    with pytest.raises(KeyError):
        _load_latest(workspace)


@pytest.mark.parametrize('hook_name', ['pre-commit', 'pre-auto-gc'])
def test_native_apply_rejects_configured_hook(
    native_workspace: Workspace,
    hook_name: str,
) -> None:
    """Do not let a successful formatter hook publish altered native bytes."""
    workspace = native_workspace
    workspace.git('config', 'core.hooksPath', 'hooks')
    (workspace.root / 'hooks').mkdir()
    hook = workspace.root / 'hooks' / hook_name
    hook.write_text(f'#!/bin/sh\nprintf "formatted\\n" > "{_PATH}"\n')
    hook.chmod(S_IRWXU)
    base = workspace.head

    with pytest.raises(PersistenceConflictError, match=f'Git hook {hook_name}'):
        _apply(workspace, (NativeArtifactEdit(_PATH, _BEFORE, _AFTER),))

    assert workspace.head == base
    assert (workspace.root / _PATH).read_bytes() == _BEFORE
    assert not (workspace.root / POINTER_PATH).exists()
    _assert_unrelated_kept(workspace)


def test_native_apply_rejects_custom_clean_filter(
    native_workspace: Workspace,
) -> None:
    """Permit no configured content transform after the exact bytes check."""
    workspace = native_workspace
    (workspace.root / '.gitattributes').write_text('*.yml filter=fixture\n')
    base = workspace.head

    with pytest.raises(PersistenceConflictError, match='Git clean filters'):
        _apply(
            workspace,
            (NativeArtifactEdit(_PATH, _BEFORE, _AFTER),),
            before_publication=_reject_publication,
        )

    assert workspace.head == base
    assert not (workspace.root / POINTER_PATH).exists()


def test_native_rejects_unrelated_clean_filter(
    native_workspace: Workspace,
) -> None:
    """Prevent Git from running a clean filter during full-index refresh."""
    workspace = native_workspace
    (workspace.root / '.gitattributes').write_text(f'{NOTES_FILE} filter=fixture\n')
    _configure_observable_filter(workspace)
    index = workspace.root / '.git/index'
    original_index = index.read_bytes()
    base = workspace.head

    with pytest.raises(PersistenceConflictError, match='Git clean filters'):
        _apply(workspace, (NativeArtifactEdit(_PATH, _BEFORE, _AFTER),))

    assert not (workspace.root / 'filter-ran').exists()
    assert workspace.head == base
    assert index.read_bytes() == original_index
    assert (workspace.root / NOTES_FILE).read_bytes() == WORKTREE_NOTES


@pytest.mark.parametrize('operation', ['base', 'replay', 'reopen'])
def test_native_reads_block_projection_filter(
    native_workspace: Workspace,
    operation: str,
) -> None:
    """Reject filters on tracked projections before status can execute them."""
    workspace = native_workspace
    edits = (NativeArtifactEdit(_PATH, _BEFORE, _AFTER),)
    _apply(workspace, edits)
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
            _apply, workspace, edits, before_publication=_reject_publication
        ),
        'reopen': partial(_load_latest, workspace),
    }

    with pytest.raises(PersistenceConflictError, match='Git clean filters'):
        reads[operation]()

    assert not (workspace.root / 'filter-ran').exists()


def _configure_observable_filter(workspace: Workspace) -> None:
    script = workspace.root / '.git/fixture-filter'
    script.write_text('#!/bin/sh\nprintf "ran\\n" > filter-ran\ncat\n')
    script.chmod(S_IRWXU)
    workspace.git('config', 'filter.fixture.clean', './.git/fixture-filter')


def test_native_commit_preserves_signing(native_workspace: Workspace) -> None:
    """Read machine metadata with signature display enabled and still sign commits."""
    workspace = native_workspace
    _configure_ssh_signing(workspace)
    edits = (NativeArtifactEdit(_PATH, _BEFORE, _AFTER),)

    records = _apply(workspace, edits)

    assert records[0].commit_id == workspace.head
    workspace.git('verify-commit', workspace.head)
    assert _apply(workspace, edits, before_publication=_reject_publication) == records
    assert _load_latest(workspace) == records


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
    public_key = key.with_suffix('.pub').read_bytes()
    signers.write_bytes(b'fixture@example.invalid ' + public_key)
    for option, setting in {
        'gpg.format': 'ssh',
        'user.signingkey': str(key),
        'gpg.ssh.allowedSignersFile': str(signers),
        'commit.gpgsign': 'true',
        'log.showSignature': 'true',
    }.items():
        workspace.git('config', option, setting)


def test_native_base_rejects_external_monitor(native_workspace: Workspace) -> None:
    """Do not execute an external monitor while capturing the native base."""
    workspace = native_workspace
    monitor = workspace.root / 'fixture-monitor'
    monitor.write_text('#!/bin/sh\nprintf "ran\\n" > monitor-ran\n')
    monitor.chmod(S_IRWXU)
    workspace.git('config', 'core.fsmonitor', str(monitor))
    repository = adapter.WorkspaceArtifactRepository(
        workspace.root,
        sqlite_path=workspace.database,
    )

    with pytest.raises(PersistenceConflictError, match='Git fsmonitor'):
        repository.workspace_head(native=True)

    assert not (workspace.root / 'monitor-ran').exists()


def test_native_apply_reserves_sqlite_sidecar(native_workspace: Workspace) -> None:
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


def test_native_requires_durable_approved_bytes(native_workspace: Workspace) -> None:
    """Reject same-path, same-baseline edits not approved in the saved journal."""
    workspace = native_workspace
    base = workspace.head
    with pytest.raises(PersistenceConflictError, match='durable journal'):
        _apply(
            workspace,
            (NativeArtifactEdit(_PATH, _BEFORE, b'different proposed bytes'),),
            before_publication=_reject_publication,
            approved_edits=(NativeArtifactEdit(_PATH, _BEFORE, _AFTER),),
        )
    assert workspace.head == base
    assert not (workspace.root / POINTER_PATH).exists()


def test_legacy_change_native_files_key_is_opaque(native_workspace: Workspace) -> None:
    """Preserve old projection-only metadata that coincidentally uses native_files."""
    workspace = native_workspace
    session = make_session(make_property(), make_candidates())
    repository = adapter.WorkspaceArtifactRepository(
        workspace.root,
        sqlite_path=workspace.database,
    )
    payload = {'native_files': 'historic user metadata'}
    records = repository.apply_revision(
        project_id=session.project_id,
        session_id=session.session_id,
        revision=1,
        expected_revision=0,
        source_verification_set_revision=1,
        artifacts={
            'change': {
                'artifact_id': 'change-1',
                'status': 'prepared',
                'payload': payload,
            }
        },
    )
    assert records[0].payload == payload
    assert _load_latest(workspace) == records


def _short_write(monkeypatch: pytest.MonkeyPatch, stream: BinaryIO) -> None:
    monkeypatch.setattr(stream, 'write', partial(_fail_write, stream.write))


def _fail_write(write: Callable[[bytes], int], contents: bytes) -> Never:
    write(contents[:1])
    fail(OSError, 'fixture short projection write')


def test_native_apply_rolls_back_short_write(
    native_workspace: Workspace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Leave no partial immutable file if writing one projection fails."""
    workspace = native_workspace
    base = workspace.head
    projection_dir = (workspace.root / _CHANGE_PROJECTION).parent
    open_temporary = cast(Callable[..., BinaryIO], adapter.NamedTemporaryFile)

    def interrupt(**options: object) -> BinaryIO:  # noqa: WPS430 - fixture-local fault
        stream = open_temporary(**options)
        if options.get('dir') == projection_dir:
            _short_write(monkeypatch, stream)
        return stream

    monkeypatch.setattr(adapter, 'NamedTemporaryFile', interrupt)
    with pytest.raises(
        adapter.WorkspaceWriteRejectedError,
        match='short projection write',
    ):
        _apply(workspace, (NativeArtifactEdit(_PATH, _BEFORE, _AFTER),))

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

    with pytest.raises(PersistenceConflictError):
        _apply(
            workspace,
            (NativeArtifactEdit(_PATH, _BEFORE, _AFTER),),
            before_publication=partial(target.write_bytes, incoming),
        )

    assert target.read_bytes() == incoming
    assert not (workspace.root / POINTER_PATH).exists()
    assert workspace.head == base


def test_native_replay_recovers_git_witness(
    native_workspace: Workspace,
) -> None:
    """Retry the already-published exact edit without a second native commit."""
    workspace = native_workspace
    edit = NativeArtifactEdit(_PATH, _BEFORE, _AFTER)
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
            (NativeArtifactEdit(_PATH, b'another approved baseline', _AFTER),),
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
    edit = NativeArtifactEdit(_PATH, _BEFORE, _AFTER)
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
