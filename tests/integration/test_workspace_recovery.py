"""Exercise workspace commit recovery through fresh service instances."""

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from sqlalchemy.exc import IntegrityError
from tests.integration import workspace_fixtures as fixtures
from tests.integration.workspace_expectations import (
    assert_blocked,
    assert_g2,
    assert_managed_revision,
    assert_no_authorized_results,
    assert_unrelated_work_preserved,
)

from invariant_clarification.domain.errors import PersistenceConflictError
from invariant_clarification.service import LocalVerificationService
from invariant_clarification.service.models import StateResponse

_POST_COMMIT_WRITES = (
    pytest.param('managed_artifact_revisions', id='managed-write'),
    pytest.param('project_artifact_revisions', id='session-snapshot'),
)


@pytest.mark.parametrize('table', _POST_COMMIT_WRITES)
@SVCs('invariant-clarification:SVC_CORE_APP_0003.3b')
def test_restart_replays_only_pending_operation(
    workspace: fixtures.Workspace, table: str
) -> None:
    """Either post-commit SQLite failure blocks G2 until exact replay."""
    pending = fixtures.interrupt_post_commit_write(workspace, table)
    fresh = workspace.service()
    opened = fresh.open_project()
    assert opened.session_revision == pending.previous.session_revision
    assert_no_authorized_results(opened)
    assert_no_authorized_results(pending.service.get_state())
    assert_blocked(fresh.check_readiness())

    recovered = fixtures.submit_check(fresh, pending.previous, fixtures.NEXT_CHECK)

    _assert_original_commit_replayed(workspace, pending, recovered)
    assert_unrelated_work_preserved(workspace)


def _assert_original_commit_replayed(
    workspace: fixtures.Workspace,
    pending: fixtures.InterruptedWrite,
    recovered: StateResponse,
) -> None:
    revision = pending.previous.session_revision + 1
    paths = workspace.changed_paths(pending.commit)
    for state in (recovered, workspace.service().open_project()):
        assert state.session_revision == revision
        assert_g2(state, fixtures.NEXT_CHECK)
        assert_managed_revision(state, revision, pending.commit, paths)
    assert workspace.head == pending.commit


@pytest.mark.parametrize('table', _POST_COMMIT_WRITES)
def test_replay_rejects_changed_evidence_or_head(
    workspace: fixtures.Workspace, table: str
) -> None:
    """Reject a retry that would redirect the pending operation."""
    pending = fixtures.interrupt_post_commit_write(workspace, table)
    previous = pending.previous
    fresh = workspace.service()
    assert_no_authorized_results(fresh.open_project())
    with pytest.raises(PersistenceConflictError):
        fixtures.submit_check(fresh, previous, fixtures.NEXT_CHECK, passed=False)
    with pytest.raises(PersistenceConflictError):
        fixtures.submit_check(fresh, previous, 'different-check')
    with pytest.raises(PersistenceConflictError):
        fresh.apply_answer('reject', previous.session_revision)
    assert_no_authorized_results(
        LocalVerificationService(workspace.database).open_project()
    )

    workspace.git('commit', '--amend', '--only', '-m', 'chore: replace pending commit')
    replacement = workspace.head
    with pytest.raises(PersistenceConflictError, match='pending intent'):
        fixtures.submit_check(fresh, previous, fixtures.NEXT_CHECK)
    assert workspace.head == replacement

    workspace.git('update-ref', 'HEAD', pending.commit, replacement)
    assert fixtures.submit_check(fresh, previous, fixtures.NEXT_CHECK).readiness.ready
    assert workspace.head == pending.commit


def test_restart_requires_original_commit(workspace: fixtures.Workspace) -> None:
    """Identical projections alone cannot restore the G2 binding."""
    service = workspace.service()
    authorized = fixtures.submit_check(
        service, fixtures.approve_rule(service), fixtures.FIRST_CHECK
    )
    assert authorized.readiness.ready
    assert_no_authorized_results(
        LocalVerificationService(workspace.database).open_project()
    )

    workspace.git('commit', '--amend', '--only', '-m', 'chore: replace commit')
    fresh = workspace.service()

    assert_no_authorized_results(fresh.open_project())
    with pytest.raises(PersistenceConflictError, match='prior workspace commit'):
        fixtures.submit_check(fresh, authorized, fixtures.NEXT_CHECK)


def test_restart_rejects_mismatched_evidence(workspace: fixtures.Workspace) -> None:
    """Valid older evidence cannot authorize the newer managed artifact revision."""
    service = workspace.service()
    previous = fixtures.submit_check(
        service, fixtures.approve_rule(service), fixtures.FIRST_CHECK
    )
    latest = fixtures.submit_check(service, previous, fixtures.NEXT_CHECK)
    assert latest.readiness.ready
    fixtures.replace_latest_evidence(workspace.database, previous, latest)

    assert_no_authorized_results(workspace.service().open_project())


def test_unbound_commit_does_not_authorize(workspace: fixtures.Workspace) -> None:
    """If saving the binding fails, do not adopt an unidentified Git commit."""
    service = workspace.service()
    approved = fixtures.approve_rule(service)
    head = workspace.head
    with (
        fixtures.reject_sqlite_write(
            workspace.database, 'UPDATE ON pending_workspace_writes'
        ),
        pytest.raises(IntegrityError, match=fixtures.SQLITE_FAILURE),
    ):
        fixtures.submit_check(service, approved, fixtures.FIRST_CHECK)
    committed = workspace.head
    assert committed != head

    without_workspace = LocalVerificationService(workspace.database)
    assert_no_authorized_results(without_workspace.open_project())
    with pytest.raises(PersistenceConflictError, match='requires the project root'):
        fixtures.submit_check(without_workspace, approved, 'different-check')
    service = workspace.service()
    assert_no_authorized_results(service.open_project())
    with pytest.raises(PersistenceConflictError, match='no durable binding'):
        fixtures.submit_check(service, approved, fixtures.FIRST_CHECK)
    assert workspace.head == committed
