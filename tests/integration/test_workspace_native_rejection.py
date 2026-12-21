"""Exercise native publication preconditions and index rollback against Git."""

import sqlite3
from contextlib import closing
from stat import S_IXUSR

import pytest
from tests.integration import artifact_fixtures as fixtures
from tests.integration.workspace_expectations import assert_unrelated_work_preserved
from tests.integration.workspace_fixtures import POINTER_PATH, Workspace

from invariant_clarification.domain.errors import PersistenceConflictError
from invariant_clarification.service.artifacts import (
    NativeArtifactEdit,
    WorkspaceArtifactRepository,
    WorkspaceWriteRejectedError,
)

native_workspace = fixtures.native_workspace


_EDITS = (
    NativeArtifactEdit(
        fixtures.NATIVE_PATH, fixtures.NATIVE_BEFORE, fixtures.NATIVE_AFTER
    ),
)


@pytest.mark.parametrize(
    ('attempt', 'message'),
    [
        ('explicit-edit', 'native edit requires a bound write intent'),
        ('metadata-only', 'native metadata requires explicit edits'),
    ],
)
def test_native_metadata_requires_bound_intent(
    native_workspace: Workspace, attempt: str, message: str
) -> None:
    """Reject explicit edits without an intent or a projection-only native claim."""
    head = native_workspace.head
    repository = WorkspaceArtifactRepository(
        native_workspace.root, sqlite_path=native_workspace.database
    )
    edits = _EDITS if attempt == 'explicit-edit' else None
    payload = {} if edits else {'native_files_format': 'sha256-v1'}
    with pytest.raises(PersistenceConflictError, match=message):
        repository.apply_revision(
            project_id='project-1',
            session_id='session-1',
            revision=1,
            expected_revision=0,
            source_verification_set_revision=1,
            artifacts={
                'change': {
                    **fixtures.artifact_payload('change', 'change-1'),
                    'payload': payload,
                }
            },
            native_edits=edits,
        )
    assert native_workspace.head == head
    target = native_workspace.root / fixtures.NATIVE_PATH
    assert target.read_bytes() == fixtures.NATIVE_BEFORE
    assert not (native_workspace.root / POINTER_PATH).exists()


@pytest.mark.parametrize(
    ('payload', 'message'),
    [
        ({'native_files': {}}, 'native edit differs from change metadata'),
        ({'native_files_format': 'unknown'}, 'unsupported native metadata format'),
    ],
)
def test_change_metadata_must_match_native_edits(
    native_workspace: Workspace, payload: dict[str, object], message: str
) -> None:
    """Only the approved edits may describe a native change revision."""
    head = native_workspace.head
    with pytest.raises(PersistenceConflictError, match=message):
        fixtures.apply_native_revision(native_workspace, _EDITS, change_payload=payload)
    assert native_workspace.head == head
    assert not (native_workspace.root / POINTER_PATH).exists()
    target = native_workspace.root / fixtures.NATIVE_PATH
    assert target.read_bytes() == fixtures.NATIVE_BEFORE
    records = fixtures.apply_native_revision(native_workspace, _EDITS)
    assert fixtures.load_latest(native_workspace) == records
    assert_unrelated_work_preserved(native_workspace)


def test_native_replay_requires_started_marker(native_workspace: Workspace) -> None:
    """Matching Git files alone cannot stand in for the journal's publication phase."""
    records = fixtures.apply_native_revision(native_workspace, _EDITS)
    head = native_workspace.head
    update = 'UPDATE pending_workspace_write_operations SET publication_started = ?'
    with closing(sqlite3.connect(native_workspace.database)) as connection:
        connection.execute(update, (0,))
        connection.commit()
        with pytest.raises(
            PersistenceConflictError, match='publication was not recorded'
        ):
            fixtures.apply_native_revision(native_workspace, _EDITS)
        assert native_workspace.head == head
        target = native_workspace.root / fixtures.NATIVE_PATH
        assert target.read_bytes() == fixtures.NATIVE_AFTER
        connection.execute(update, (1,))
        connection.commit()

    assert fixtures.apply_native_revision(native_workspace, _EDITS) == records
    assert native_workspace.head == head


def test_converted_staged_projection_rolls_back(native_workspace: Workspace) -> None:
    """Git attribute conversion may not silently change projected artifact bytes."""
    head = native_workspace.head
    attrs = native_workspace.root / '.gitattributes'
    attrs.write_text(f'{fixtures.CHANGE_PROJECTION} working-tree-encoding=ISO-8859-1\n')
    with pytest.raises(
        WorkspaceWriteRejectedError, match='staged projection content mismatch'
    ):
        fixtures.apply_native_revision(
            native_workspace, _EDITS, change_payload={'summary': 'Résumé'}
        )
    assert native_workspace.head == head
    target = native_workspace.root / fixtures.NATIVE_PATH
    assert target.read_bytes() == fixtures.NATIVE_BEFORE
    assert not (native_workspace.root / POINTER_PATH).exists()
    assert_unrelated_work_preserved(native_workspace)


def test_native_write_rejects_dirty_mode(native_workspace: Workspace) -> None:
    """Unchanged bytes do not make a local executable-mode edit safe to overwrite."""
    native_workspace.git('config', 'core.filemode', 'true')
    head = native_workspace.head
    target = native_workspace.root / fixtures.NATIVE_PATH
    mode = target.stat().st_mode
    target.chmod(mode | S_IXUSR)
    with pytest.raises(
        PersistenceConflictError, match='native workspace has pre-existing changes'
    ):
        fixtures.apply_native_revision(native_workspace, _EDITS)
    assert target.stat().st_mode & S_IXUSR
    assert target.read_bytes() == fixtures.NATIVE_BEFORE
    assert native_workspace.head == head
    target.chmod(mode)
    records = fixtures.apply_native_revision(native_workspace, _EDITS)
    assert records[0].commit_id == native_workspace.head
    assert target.read_bytes() == fixtures.NATIVE_AFTER
