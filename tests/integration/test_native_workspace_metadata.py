"""Verify native edit validation and durable digest binding on reopen."""

import json
import sqlite3
from collections.abc import Generator
from contextlib import closing, contextmanager
from typing import cast

import pytest
from tests.integration import artifact_fixtures as fixtures
from tests.integration.workspace_fixtures import POINTER_PATH, Workspace
from tests.unit.fixtures import make_candidates, make_property, make_session

from invariant_clarification.domain.errors import PersistenceConflictError
from invariant_clarification.service import artifacts as adapter
from invariant_clarification.service.artifacts import NativeArtifactEdit

native_workspace = fixtures.native_workspace

_PATH = fixtures.NATIVE_PATH
_BEFORE = fixtures.NATIVE_BEFORE
_AFTER = fixtures.NATIVE_AFTER
_EDIT = NativeArtifactEdit(_PATH, _BEFORE, _AFTER)
_DIGEST_LENGTH = 64
_SHA256 = '0' * _DIGEST_LENGTH
_UPDATE_PAYLOAD = (
    "UPDATE managed_artifact_revisions SET payload = ? WHERE kind = 'change'"
)

_apply = fixtures.apply_native_revision
_load_latest = fixtures.load_latest
_reject_publication = fixtures.reject_publication


@pytest.mark.parametrize(
    ('edits', 'message'),
    [
        pytest.param((object(),), 'trusted native artifact edits', id='untrusted'),
        pytest.param((_EDIT, _EDIT), 'duplicate native artifact edit', id='duplicate'),
        pytest.param(
            (NativeArtifactEdit(_PATH, _BEFORE, cast(bytes, 'text')),),
            'native artifact edit bytes',
            id='text-replacement',
        ),
        pytest.param(
            (NativeArtifactEdit(_PATH, cast(bytes, 'text'), _AFTER),),
            'native artifact edit bytes',
            id='text-baseline',
        ),
        pytest.param(
            (NativeArtifactEdit('reqstool/\udcff.yml', None, _AFTER),),
            'native paths must be valid UTF-8',
            id='non-utf8-path',
        ),
    ],
)
def test_native_apply_rejects_malformed_edits(
    native_workspace: Workspace,
    edits: tuple[NativeArtifactEdit, ...],
    message: str,
) -> None:
    """Reject invalid approval inputs before changing Git or native files."""
    workspace = native_workspace
    base = workspace.head

    with pytest.raises(PersistenceConflictError, match=message):
        _apply(workspace, edits, before_publication=_reject_publication)

    assert workspace.head == base
    assert (workspace.root / _PATH).read_bytes() == _BEFORE
    assert not (workspace.root / POINTER_PATH).exists()
    with pytest.raises(KeyError):
        _load_latest(workspace)


@pytest.mark.parametrize(
    ('file_metadata', 'message'),
    [
        pytest.param([], 'invalid stored native file metadata', id='not-a-file-map'),
        pytest.param(
            {_PATH: 'not a digest map'},
            'invalid stored native file metadata',
            id='not-a-digest-map',
        ),
        pytest.param(
            {_PATH: {'after_sha256': _SHA256}},
            'invalid stored native file digests',
            id='missing-baseline-key',
        ),
        pytest.param(
            {_PATH: {'after_sha256': 'x' * _DIGEST_LENGTH, 'before_sha256': None}},
            'invalid stored native file digests',
            id='nonhex-replacement-digest',
        ),
        pytest.param(
            {_PATH: {'after_sha256': _SHA256, 'before_sha256': 1}},
            'invalid stored native file digests',
            id='nontext-baseline-digest',
        ),
    ],
)
def test_native_reopen_rejects_corrupted_digests(
    native_workspace: Workspace, file_metadata: object, message: str
) -> None:
    """Stop reopening a published revision when its SQLite file binding is malformed."""
    workspace = native_workspace
    records = _apply(workspace, (_EDIT,))

    with (
        _corrupt_sqlite_file_binding(workspace, file_metadata),
        pytest.raises(PersistenceConflictError, match=message),
    ):
        _load_latest(workspace)

    assert workspace.head == records[0].commit_id
    assert _load_latest(workspace) == records


def test_native_reopen_checks_parent_bytes(
    native_workspace: Workspace,
) -> None:
    """Reject changed parent bytes even when published Git and worktree bytes agree."""
    workspace = native_workspace
    approved_blob = workspace.git('rev-parse', f'HEAD:{_PATH}')
    records = _apply(workspace, (_EDIT,))
    altered = workspace.root.parent / 'altered-baseline'
    altered.write_bytes(b'different historical bytes\n')
    replacement_blob = workspace.git('hash-object', '-w', str(altered))
    workspace.git('replace', approved_blob, replacement_blob)

    with pytest.raises(PersistenceConflictError, match='native artifact parent bytes'):
        _load_latest(workspace)

    assert workspace.head == records[0].commit_id
    assert (workspace.root / _PATH).read_bytes() == _AFTER
    workspace.git('replace', '-d', approved_blob)
    assert _load_latest(workspace) == records


@contextmanager
def _corrupt_sqlite_file_binding(
    workspace: Workspace, file_metadata: object
) -> Generator[None]:
    with closing(sqlite3.connect(workspace.database)) as connection:
        saved = connection.execute(
            "SELECT payload FROM managed_artifact_revisions WHERE kind = 'change'"
        ).fetchone()[0]
        payload = json.loads(saved)
        payload['native_files'] = file_metadata
        with connection:
            connection.execute(_UPDATE_PAYLOAD, (json.dumps(payload),))
        try:
            yield
        finally:
            with connection:
                connection.execute(_UPDATE_PAYLOAD, (saved,))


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
