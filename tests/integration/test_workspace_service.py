"""Exercise workspace commit authorization through the public service."""

import json
from pathlib import Path

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.integration.workspace_expectations import (
    MANAGED_KINDS,
    assert_blocked,
    assert_g2,
    assert_managed_revision,
    assert_no_authorized_results,
    assert_unrelated_work_preserved,
)
from tests.integration.workspace_fixtures import (
    BASIS_ID,
    FIRST_CHECK,
    NEXT_CHECK,
    POINTER_PATH,
    Workspace,
    approve_rule,
    submit_check,
)

from invariant_clarification.domain.errors import (
    PersistenceConflictError,
    ProjectStateError,
)
from invariant_clarification.persistence.sqlite import WorkspaceWriteJournal
from invariant_clarification.service import LocalVerificationService
from invariant_clarification.service.models import StateResponse


@SVCs(
    'invariant-clarification:SVC_CORE_APP_0003',
    'invariant-clarification:SVC_CORE_APP_0003.3',
)
def test_g2_commit_survives_restart(workspace: Workspace) -> None:
    """Authorize G2 only after committing the exact managed revision."""
    service = workspace.service()
    parent = workspace.head
    approved = approve_rule(service)
    assert_no_authorized_results(workspace.service().open_project())
    assert workspace.head == parent

    authorized = submit_check(service, approved, FIRST_CHECK, basis_id=BASIS_ID)

    _assert_commit_survives_restart(workspace, parent, approved, authorized)
    assert_unrelated_work_preserved(workspace)


def _assert_commit_survives_restart(
    workspace: Workspace,
    parent: str,
    approved: StateResponse,
    authorized: StateResponse,
) -> None:
    commit = workspace.head
    revision = approved.session_revision + 1
    paths = _assert_committed_projections(workspace, approved, revision, commit)
    assert workspace.git('show', '-s', '--format=%P', commit) == parent

    reopened = workspace.service().open_project()

    assert workspace.head == commit
    for state in (authorized, reopened):
        assert_g2(state, FIRST_CHECK)
        assert_managed_revision(state, revision, commit, paths)


def _assert_committed_projections(
    workspace: Workspace, approved: StateResponse, revision: int, commit: str
) -> list[str]:
    directory = POINTER_PATH.parent / 'revisions' / str(revision)
    paths = [
        POINTER_PATH.as_posix(),
        *((directory / f'{kind}.json').as_posix() for kind in MANAGED_KINDS),
    ]
    assert workspace.changed_paths(commit) == paths

    decision = json.loads(
        workspace.git('show', f'{commit}:{directory.as_posix()}/decision.json')
    )
    requirement = approved.verification_set.requirement_revision
    assert decision['artifact_id'] == BASIS_ID
    payload = decision['payload']
    assert payload['basis_id'] == BASIS_ID
    assert payload['requirement_id'] == requirement.requirement_id
    assert payload['revision'] == requirement.revision
    return paths


class TestWorkspaceRejection:
    """Preserve session state and block authorization when the workspace rejects it."""

    def test_failed_open_clears_authorization(self, workspace: Workspace) -> None:
        """Failed open clears G2 even when drift is fixed before the next read."""
        service = workspace.service()
        assert_g2(
            submit_check(service, approve_rule(service), FIRST_CHECK), FIRST_CHECK
        )
        pointer = workspace.root / POINTER_PATH
        original = pointer.read_bytes()
        pointer.write_bytes(b'{}\n')

        with pytest.raises(PersistenceConflictError):
            service.open_project()

        pointer.write_bytes(original)
        assert_blocked(service.check_readiness())
        assert_no_authorized_results(service.get_state())
        assert_g2(service.open_project(), FIRST_CHECK)

    @pytest.mark.parametrize('first_reader', ['state', 'readiness'])
    def test_external_reads_revalidate_workspace(
        self, workspace: Workspace, first_reader: str
    ) -> None:
        """Both public readers detect drift without requiring a second open."""
        service = workspace.service()
        assert submit_check(service, approve_rule(service), FIRST_CHECK).readiness.ready
        (workspace.root / POINTER_PATH).write_bytes(b'{}\n')

        if first_reader == 'state':
            assert_no_authorized_results(service.get_state())
        else:
            assert_blocked(service.check_readiness())

    def test_preflight_refusal_releases_reservation(self, workspace: Workspace) -> None:
        """A clean pointer from another database cannot reserve the next write."""
        foreign_service = LocalVerificationService(
            workspace.database.with_name('previous.sqlite3'),
            project_root=workspace.root,
        )
        previous = submit_check(
            foreign_service, approve_rule(foreign_service), FIRST_CHECK
        )
        submit_check(foreign_service, previous, NEXT_CHECK)
        service = workspace.service()
        approved = approve_rule(service)
        head = workspace.head

        with pytest.raises(
            PersistenceConflictError, match='managed workspace pointer is divergent'
        ):
            submit_check(service, approved, NEXT_CHECK)

        assert workspace.head == head
        assert service.get_state().session_revision == approved.session_revision
        assert not WorkspaceWriteJournal(workspace.database).is_pending(
            approved.session_id
        )

        workspace.git('rm', '-r', '--', POINTER_PATH.parent.as_posix())
        workspace.git(
            'commit',
            '--quiet',
            '--only',
            '-m',
            'chore: remove previous database projections',
            '--',
            POINTER_PATH.parent.as_posix(),
        )
        assert_g2(submit_check(service, approved, FIRST_CHECK), FIRST_CHECK)


def test_blocked_revision_clears_authorization(workspace: Workspace) -> None:
    """Failed check evidence supersedes G2 without losing the next write's base."""
    service = workspace.service()
    authorized = submit_check(service, approve_rule(service), FIRST_CHECK)
    blocked = submit_check(service, authorized, NEXT_CHECK, passed=False)
    assert_no_authorized_results(blocked)

    fresh = workspace.service()
    assert_no_authorized_results(fresh.open_project())
    assert submit_check(fresh, blocked, 'check-3').readiness.ready


def test_wrong_project_keeps_active_session(workspace: Workspace) -> None:
    """A rejected project open must not disrupt the active session."""
    service = workspace.service()
    authorized = submit_check(service, approve_rule(service), FIRST_CHECK)

    with pytest.raises(ProjectStateError, match='another project or session'):
        service.open_project('other-project', session_id=authorized.session_id)

    assert service.get_state().authorization == authorized.authorization
    assert_g2(submit_check(service, authorized, NEXT_CHECK), NEXT_CHECK)


@SVCs('invariant-clarification:SVC_CORE_APP_0003.2')
def test_workspace_database_survives_chdir(
    workspace: Workspace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Opening and publishing after chdir use the originally configured database."""
    elsewhere = tmp_path / 'elsewhere'
    elsewhere.mkdir()
    monkeypatch.chdir(tmp_path)
    service = LocalVerificationService(
        workspace.database.name, project_root=workspace.root
    )
    monkeypatch.chdir(elsewhere)

    published = submit_check(service, approve_rule(service), FIRST_CHECK)

    reopened = workspace.service().open_project()
    assert reopened.session_revision == published.session_revision
    assert_g2(reopened, FIRST_CHECK)
    assert not (elsewhere / workspace.database.name).exists()
