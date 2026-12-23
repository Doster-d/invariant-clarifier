"""Exercise rejected workspace writes and corrected submissions."""

from stat import S_IRWXU

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.integration.workspace_expectations import (
    assert_g2,
    assert_managed_revision,
    assert_no_authorized_results,
    assert_unrelated_work_preserved,
)
from tests.integration.workspace_fixtures import (
    CHANGE_ID,
    FIRST_CHECK,
    NEXT_CHECK,
    POINTER_PATH,
    Workspace,
    approve_rule,
    submit_check,
)
from tests.integration.workspace_git import TimeoutAfterGit

from invariant_clarification.domain.errors import (
    PersistenceConflictError,
    WorkspaceReconciliationError,
)
from invariant_clarification.persistence.workspace import _git
from invariant_clarification.service import LocalVerificationService
from invariant_clarification.service.models import StateResponse


@pytest.mark.parametrize('previous_check', [None, FIRST_CHECK])
def test_duplicate_id_does_not_reserve_revision(
    workspace: Workspace,
    previous_check: str | None,
) -> None:
    """Reject duplicate IDs before changing either approval or G2 state."""
    service = workspace.service()
    state = approve_rule(service)
    if previous_check is not None:
        state = submit_check(service, state, previous_check)
        assert_g2(state, previous_check)
    head = workspace.head
    before = service.get_state()
    check_id = FIRST_CHECK if previous_check is None else NEXT_CHECK

    with pytest.raises(ValueError, match='artifact identifiers must be unique'):
        submit_check(service, state, check_id, basis_id=CHANGE_ID)

    assert workspace.head == head
    assert service.get_state() == before
    assert_g2(submit_check(service, state, check_id), check_id)


def test_clean_rejection_releases_intent(workspace: Workspace) -> None:
    """Once Git rejects the commit cleanly, the next request can use new evidence."""
    service = workspace.service()
    approved = approve_rule(service)
    head = workspace.head
    hook = workspace.root / '.git/hooks/pre-commit'
    hook.write_text('#!/bin/sh\necho "rejected test commit" >&2\nexit 1\n')
    hook.chmod(S_IRWXU)

    with pytest.raises(
        PersistenceConflictError, match='Git workspace operation failed'
    ) as rejected:
        submit_check(service, approved, FIRST_CHECK)

    assert 'rejected test commit' not in str(rejected.value)

    assert workspace.head == head
    assert_no_authorized_results(service.get_state())
    hook.unlink()
    assert submit_check(service, approved, NEXT_CHECK).readiness.ready


def test_staging_timeout_releases_intent(
    workspace: Workspace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify rollback and retry after a timeout during staging."""
    service = workspace.service()
    approved = approve_rule(service)
    head = workspace.head
    with monkeypatch.context() as patch:
        patch.setattr(_git, 'run_git', TimeoutAfterGit('add'))
        with pytest.raises(
            PersistenceConflictError, match='Git workspace operation timed out'
        ):
            submit_check(service, approved, FIRST_CHECK)

    assert workspace.head == head
    assert (
        workspace.git('status', '--porcelain', '--', POINTER_PATH.parent.as_posix())
        == ''
    )
    assert_unrelated_work_preserved(workspace)
    assert_no_authorized_results(service.get_state())
    assert_g2(submit_check(service, approved, NEXT_CHECK), NEXT_CHECK)


def _assert_uncertain_commit(
    service: LocalVerificationService,
    approved: StateResponse,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with monkeypatch.context() as patch:
        patch.setattr(_git, 'run_git', TimeoutAfterGit('commit'))
        with pytest.raises(
            WorkspaceReconciliationError, match='pending workspace publication'
        ) as error:
            submit_check(service, approved, FIRST_CHECK)
        assert isinstance(error.value.__cause__, _git.GitWorkspaceTimeoutError)
        assert str(error.value.__cause__) not in str(error.value)


@SVCs('invariant-clarification:SVC_CORE_APP_0003.3c')
def test_timed_out_commit_requires_exact_replay(
    workspace: Workspace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keep the original commit pending if Git stops responding after publishing."""
    service = workspace.service()
    approved = approve_rule(service)
    head = workspace.head
    _assert_uncertain_commit(service, approved, monkeypatch)

    commit = workspace.head
    assert commit != head
    assert workspace.git('rev-list', f'{head}..{commit}') == commit
    assert_no_authorized_results(service.get_state())
    service = workspace.service()
    approved = service.open_project()
    assert_no_authorized_results(approved)
    recovered = submit_check(service, approved, FIRST_CHECK)
    assert_g2(recovered, FIRST_CHECK)
    assert_managed_revision(
        recovered,
        approved.session_revision + 1,
        commit,
        workspace.changed_paths(commit),
    )
    assert workspace.head == commit
    assert workspace.service().open_project() == recovered


def test_dirty_workspace_accepts_corrected_retry(workspace: Workspace) -> None:
    """A rejected first write must not reserve the accepted check evidence."""
    service = workspace.service()
    approved = approve_rule(service)
    initial_commit = workspace.head
    pointer = workspace.root / POINTER_PATH
    pointer.parent.mkdir(parents=True)
    pointer.write_text('operator draft\n')

    with pytest.raises(PersistenceConflictError, match='pre-existing changes'):
        submit_check(service, approved, FIRST_CHECK)

    assert pointer.read_text() == 'operator draft\n'
    assert workspace.head == initial_commit
    assert_no_authorized_results(service.get_state())
    pointer.unlink()

    reopened = workspace.service()
    assert_g2(submit_check(reopened, reopened.open_project(), NEXT_CHECK), NEXT_CHECK)
