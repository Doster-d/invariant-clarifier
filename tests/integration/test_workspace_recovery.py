"""Exercise workspace commit recovery through fresh service instances."""

import sqlite3
from contextlib import closing
from pathlib import Path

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
_DROP_OPERATION_TABLE = 'DROP TABLE pending_workspace_write_operations'


@pytest.mark.parametrize('table', _POST_COMMIT_WRITES)
@pytest.mark.parametrize('layout', ['current', 'legacy'])
@SVCs('invariant-clarification:SVC_CORE_APP_0003.3b')
def test_restart_replays_only_pending_operation(
    workspace: fixtures.Workspace, table: str, layout: str
) -> None:
    """Either post-commit SQLite failure blocks G2 until exact replay."""
    pending = fixtures.interrupt_post_commit_write(workspace, table)
    if layout == 'legacy':
        with closing(sqlite3.connect(workspace.database)) as connection:
            connection.execute(_DROP_OPERATION_TABLE)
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


class TestUnboundWorkspaceRecovery:
    """Require proof of the pending commit's identity before recovery."""

    @pytest.fixture
    def pending(self, workspace: fixtures.Workspace) -> fixtures.InterruptedWrite:
        """Publish the second check while SQLite refuses to bind the commit."""
        service = workspace.service()
        previous = fixtures.submit_check(
            service, fixtures.approve_rule(service), fixtures.FIRST_CHECK
        )
        assert previous.readiness.ready
        head = workspace.head
        with (
            fixtures.reject_sqlite_write(
                workspace.database, 'UPDATE ON pending_workspace_writes'
            ),
            pytest.raises(IntegrityError, match=fixtures.SQLITE_FAILURE),
        ):
            fixtures.submit_check(service, previous, fixtures.NEXT_CHECK)
        committed = workspace.head
        assert workspace.git('rev-list', f'{head}..{committed}') == committed
        return fixtures.InterruptedWrite(service, previous, committed)

    @SVCs('invariant-clarification:SVC_CORE_APP_0003.3c')
    def test_restart_recovers_before_sqlite_binding(
        self, workspace: fixtures.Workspace, pending: fixtures.InterruptedWrite
    ) -> None:
        """Only the project workspace can reconcile and authorize the pending commit."""
        without_workspace = LocalVerificationService(workspace.database)
        assert_no_authorized_results(without_workspace.open_project())
        with pytest.raises(PersistenceConflictError, match='requires the project root'):
            fixtures.submit_check(
                without_workspace, pending.previous, fixtures.NEXT_CHECK
            )

        fresh = workspace.service()
        opened = fresh.open_project()
        assert opened.session_revision == pending.previous.session_revision
        assert_no_authorized_results(opened)
        assert_no_authorized_results(pending.service.get_state())
        assert_blocked(fresh.check_readiness())

        recovered = fixtures.submit_check(fresh, pending.previous, fixtures.NEXT_CHECK)

        _assert_original_commit_replayed(workspace, pending, recovered)
        assert_unrelated_work_preserved(workspace)

    def test_rejects_same_tree_replacement(
        self, workspace: fixtures.Workspace, pending: fixtures.InterruptedWrite
    ) -> None:
        """A replacement with identical projections cannot become the bound commit."""
        workspace.git(
            'commit', '--amend', '--only', '--message', 'chore: replace pending commit'
        )
        replacement = workspace.head
        assert replacement != pending.commit
        assert workspace.git('diff', '--name-only', pending.commit, replacement) == ''

        self._assert_retry_blocked(workspace, pending.previous, replacement)

    @pytest.mark.parametrize(
        ('position', 'witness'),
        [('base', 'retained'), ('base', 'expired'), ('original', 'expired')],
    )
    def test_published_operation_requires_proof(
        self,
        workspace: fixtures.Workspace,
        pending: fixtures.InterruptedWrite,
        position: str,
        witness: str,
    ) -> None:
        """A missing witness or rewound checkout cannot complete the operation."""
        head = pending.commit
        if position == 'base':
            head = workspace.git('rev-parse', f'{head}^')
            workspace.git('switch', '--detach', head)
        if witness == 'expired':
            workspace.git('reflog', 'expire', '--expire=all', '--all')

        self._assert_retry_blocked(workspace, pending.previous, head)

    def test_rejects_ambiguous_witness(
        self, workspace: fixtures.Workspace, pending: fixtures.InterruptedWrite
    ) -> None:
        """Two events carrying the same operation action cannot prove a binding."""
        base = workspace.git('rev-parse', f'{pending.commit}^')
        action = workspace.git('reflog', 'show', '-1', '--format=%gs')
        workspace.git('update-ref', '-m', action, 'HEAD', base, pending.commit)
        workspace.git('update-ref', 'HEAD', pending.commit, base)

        self._assert_retry_blocked(workspace, pending.previous, pending.commit)

    @pytest.mark.parametrize('position', ['published', 'rewound'])
    def test_rejects_legacy_unbound_commit(
        self,
        workspace: fixtures.Workspace,
        pending: fixtures.InterruptedWrite,
        position: str,
    ) -> None:
        """A legacy unbound row cannot adopt or republish a commit."""
        with closing(sqlite3.connect(workspace.database)) as connection:
            connection.execute(_DROP_OPERATION_TABLE)
        head = pending.commit
        if position == 'rewound':
            head = workspace.git('rev-parse', f'{head}^')
            workspace.git('switch', '--detach', head)

        self._assert_retry_blocked(workspace, pending.previous, head)

    def _assert_retry_blocked(
        self, workspace: fixtures.Workspace, previous: StateResponse, head: str
    ) -> None:
        fresh = workspace.service()
        assert_no_authorized_results(fresh.open_project())
        with pytest.raises(PersistenceConflictError):
            fixtures.submit_check(fresh, previous, fixtures.NEXT_CHECK)
        observed = workspace.service().open_project()
        assert observed.session_revision == previous.session_revision
        assert_no_authorized_results(observed)
        assert workspace.head == head
        assert_unrelated_work_preserved(workspace)


class TestUnstartedWorkspaceRecovery:
    """Retry the exact operation after correcting a failure before publication."""

    def test_exact_retry_after_symlink_is_removed(
        self, workspace: fixtures.Workspace, tmp_path: Path
    ) -> None:
        """Neither pure preflight nor SQLite start failure can publish a commit."""
        service = workspace.service()
        approved = fixtures.approve_rule(service)
        head = workspace.head
        linked, outside = self._ignore_projection(
            workspace, tmp_path, approved.session_revision + 1
        )

        with pytest.raises(
            PersistenceConflictError, match='managed workspace path is a symlink'
        ):
            fixtures.submit_check(service, approved, fixtures.FIRST_CHECK)
        assert workspace.head == head
        assert linked.is_symlink()
        assert_no_authorized_results(service.get_state())
        linked.unlink()
        (workspace.root / '.gitignore').unlink()
        self._assert_retry_after_marker_failure(workspace, approved, head, linked)
        assert outside.read_bytes() == b'outside projection'
        assert_unrelated_work_preserved(workspace)

    def _ignore_projection(
        self, workspace: fixtures.Workspace, tmp_path: Path, revision: int
    ) -> tuple[Path, Path]:
        relative = (
            fixtures.POINTER_PATH.parent
            / 'revisions'
            / str(revision)
            / 'authorization.json'
        )
        linked = workspace.root / relative
        outside = tmp_path / 'outside.json'
        outside.write_bytes(b'outside projection')
        linked.parent.mkdir(parents=True)
        linked.symlink_to(outside)
        (workspace.root / '.gitignore').write_text(f'/{relative.as_posix()}\n')
        return linked, outside

    def _assert_retry_after_marker_failure(
        self,
        workspace: fixtures.Workspace,
        approved: StateResponse,
        head: str,
        linked: Path,
    ) -> None:
        service = workspace.service()
        assert_no_authorized_results(service.open_project())
        with (
            fixtures.reject_sqlite_write(
                workspace.database, 'UPDATE ON pending_workspace_write_operations'
            ),
            pytest.raises(IntegrityError, match=fixtures.SQLITE_FAILURE),
        ):
            fixtures.submit_check(service, approved, fixtures.FIRST_CHECK)
        assert workspace.head == head
        assert not linked.exists()
        assert not (workspace.root / fixtures.POINTER_PATH).exists()
        assert (
            workspace.git(
                'status', '--porcelain', '--', fixtures.POINTER_PATH.parent.as_posix()
            )
            == ''
        )

        assert_g2(
            fixtures.submit_check(service, approved, fixtures.FIRST_CHECK),
            fixtures.FIRST_CHECK,
        )
        assert workspace.git('rev-list', f'{head}..HEAD') == workspace.head
