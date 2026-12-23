"""Revoke native G2 when committed or persisted authority is missing or stale."""

import sqlite3
from contextlib import closing

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.integration import native_gate_example as example
from tests.integration import native_gate_fixtures as native_gate
from tests.integration import workspace_fixtures as fixtures
from tests.integration.workspace_expectations import assert_no_authorized_results

from invariant_clarification.domain.errors import PersistenceConflictError
from invariant_clarification.service.models import StateResponse

preparation = native_gate.preparation


@pytest.mark.parametrize('path', [example.PREDICATE, example.CASE_PATH])
def test_native_drift_revokes_g2(
    workspace: fixtures.Workspace,
    preparation: native_gate.Preparation,
    path: str,
) -> None:
    """Revoke G2 even when drift affects a registry that was not staged."""
    authorized = preparation.publish()
    with pytest.raises(PersistenceConflictError):
        fixtures.submit_check(preparation.service, authorized, fixtures.FIRST_CHECK)
    (workspace.root / path).write_bytes(b'true')
    assert_no_authorized_results(preparation.service.get_state())
    reopened = workspace.service()
    with pytest.raises(PersistenceConflictError):
        reopened.open_project()
    with pytest.raises(RuntimeError, match='not open'):
        fixtures.submit_check(reopened, authorized, fixtures.FIRST_CHECK)
    with pytest.raises(RuntimeError, match='not open'):
        reopened.get_state()


def test_g2_requires_the_bound_native_commit(
    workspace: fixtures.Workspace,
    preparation: native_gate.Preparation,
) -> None:
    """A byte-equivalent replacement commit cannot restore native G2."""
    preparation.publish()
    commit = workspace.head
    workspace.git('commit', '--amend', '--only', '-m', 'chore: replace native commit')
    assert workspace.head != commit
    assert_no_authorized_results(workspace.service().open_project())


@pytest.mark.parametrize(
    'missing_path',
    [
        pytest.param('$.native_preparation', id='native-mode-marker'),
        pytest.param('$.native_preparation.native_files', id='file-bindings'),
        pytest.param(
            f'$.native_preparation.native_files."{example.REQUIREMENTS}".after_sha256',
            id='file-digest',
        ),
        pytest.param('$.native_preparation.receipt', id='receipt'),
        pytest.param('$.native_preparation.receipt.base_commit', id='receipt-base'),
        pytest.param('$.native_preparation.receipt.native_approval', id='approval'),
        pytest.param('$.native_preparation.receipt.rule_stamp', id='rule-stamp'),
        pytest.param('$.workspace_commit_id', id='workspace-commit-binding'),
    ],
)
@SVCs('invariant-clarification:SVC_CORE_APP_0001.4')
def test_incomplete_native_snapshot_revokes_g2(
    workspace: fixtures.Workspace,
    preparation: native_gate.Preparation,
    missing_path: str,
) -> None:
    """Surviving Git records and cached checks cannot replace native proof."""
    issued = preparation.publish()
    assert issued.readiness.ready
    commit = workspace.head
    _remove_snapshot_field(workspace, issued, missing_path)

    reopened = workspace.service()
    blocked = reopened.open_project()
    assert blocked.session_revision == issued.session_revision
    assert blocked.readiness.evidence_mode == 'native'
    assert_no_authorized_results(blocked)
    with pytest.raises(PersistenceConflictError, match='cannot use demo checks'):
        fixtures.submit_check(reopened, blocked, fixtures.FIRST_CHECK)
    assert workspace.head == commit


def _remove_snapshot_field(
    workspace: fixtures.Workspace, issued: StateResponse, path: str
) -> None:
    with closing(sqlite3.connect(workspace.database)) as connection, connection:
        cursor = connection.execute(
            'UPDATE project_artifact_revisions SET snapshot = json_remove(snapshot, ?) '
            'WHERE session_id = ? AND revision = ? '
            'AND json_type(snapshot, ?) IS NOT NULL',
            (path, issued.session_id, issued.session_revision, path),
        )
        assert cursor.rowcount == 1
