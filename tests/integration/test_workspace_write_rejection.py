"""Exercise rejected workspace writes and corrected submissions."""

from stat import S_IRWXU

import pytest
from tests.integration.workspace_expectations import (
    assert_g2,
    assert_no_authorized_results,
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

from invariant_clarification.domain.errors import PersistenceConflictError


def test_duplicate_id_does_not_reserve_revision(workspace: Workspace) -> None:
    """Corrected input can proceed after a duplicate artifact ID is rejected."""
    service = workspace.service()
    approved = approve_rule(service)
    head = workspace.head

    with pytest.raises(ValueError, match='artifact identifiers must be unique'):
        submit_check(service, approved, FIRST_CHECK, basis_id=CHANGE_ID)

    assert workspace.head == head
    assert submit_check(service, approved, FIRST_CHECK).readiness.ready


def test_clean_rejection_releases_intent(workspace: Workspace) -> None:
    """Once Git rejects the commit cleanly, the next request can use new evidence."""
    service = workspace.service()
    approved = approve_rule(service)
    head = workspace.head
    hook = workspace.root / '.git/hooks/pre-commit'
    hook.write_text('#!/bin/sh\necho "rejected test commit" >&2\nexit 1\n')
    hook.chmod(S_IRWXU)

    with pytest.raises(PersistenceConflictError, match='rejected test commit'):
        submit_check(service, approved, FIRST_CHECK)

    assert workspace.head == head
    assert_no_authorized_results(service.get_state())
    hook.unlink()
    assert submit_check(service, approved, NEXT_CHECK).readiness.ready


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
