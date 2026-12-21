"""Assertions for the workspace service's observable results."""

from pathlib import Path

from tests.integration.workspace_fixtures import (
    NOTES_FILE,
    STAGED_NOTES,
    WORKTREE_NOTES,
    Workspace,
)
from tests.integration.workspace_git import git_bytes

from invariant_clarification.service import (
    LocalVerificationService,
    ReadinessResponse,
    StateResponse,
)

MANAGED_KINDS = ('authorization', 'change', 'decision', 'requirement', 'verification')


def assert_local_restart(database: Path, expected: StateResponse) -> None:
    """Reopen the same project and session through a new local service."""
    reader = LocalVerificationService(database)
    assert reader.open_project(expected.project_id, expected.session_id) == expected


def assert_blocked(readiness: ReadinessResponse) -> None:
    """Require a G2 denial, not merely an unready response."""
    assert not readiness.ready
    assert 'g2_not_authorized' in {entry.code for entry in readiness.diagnostics}


def assert_no_authorized_results(state: StateResponse) -> None:
    """Require the response to expose neither G2 nor a commit binding."""
    assert_blocked(state.readiness)
    assert state.authorization is None
    assert all(entry.status != 'authorized' for entry in state.artifact_results)
    assert all(entry.commit_id is None for entry in state.artifact_results)


def assert_g2(state: StateResponse, check_id: str, *additional_ids: str) -> None:
    """Require G2 based on exactly the submitted checks, in their original order."""
    assert state.readiness.ready
    assert state.authorization is not None
    assert state.authorization.level == 'G2'
    observed = tuple(check.check_id for check in state.authorization.prepared_checks)
    assert observed == (check_id, *additional_ids)


def assert_managed_revision(
    state: StateResponse, revision: int, commit: str, paths: list[str]
) -> None:
    """Require every managed artifact to point to the same Git revision."""
    assert state.artifact_revision == revision
    managed = [
        entry
        for entry in state.artifact_results
        if entry.kind in MANAGED_KINDS or entry.commit_id is not None
    ]
    assert sorted(entry.kind for entry in managed) == list(MANAGED_KINDS)
    assert {entry.commit_id for entry in managed} == {commit}
    assert {entry.revision for entry in managed} == {revision}
    assert all(entry.changed_paths == paths for entry in managed)


def assert_unrelated_work_preserved(workspace: Workspace) -> None:
    """Require both the unrelated index entry and the working copy to survive."""
    assert (
        workspace.git('status', '--porcelain', '--', NOTES_FILE) == f'MM {NOTES_FILE}'
    )
    assert git_bytes(workspace.root, 'show', f':{NOTES_FILE}') == STAGED_NOTES
    assert (workspace.root / NOTES_FILE).read_bytes() == WORKTREE_NOTES
