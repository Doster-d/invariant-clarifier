"""Verify what a second service can observe or publish after a G2 grant changes."""

from pathlib import Path
from stat import S_IRWXU
from typing import cast

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.integration.mcp_fixtures import prepared_check
from tests.integration.workspace_expectations import assert_no_authorized_results
from tests.integration.workspace_fixtures import (
    FIRST_CHECK,
    NEXT_CHECK,
    Workspace,
    approve_rule,
    submit_check,
)

from invariant_clarification.domain.errors import RevisionConflictError
from invariant_clarification.service import LocalVerificationService
from invariant_clarification.service.models import DemoPreparedCheckRequest

_DATABASE = 'service.sqlite3'


@pytest.mark.parametrize('worktree', [False, True])
def test_open_reader_observes_g2_revocation(
    workspace: Workspace, *, worktree: bool
) -> None:
    """An old Git projection must not outlive a newer, blocked SQLite revision."""
    root = workspace.root if worktree else None
    writer = LocalVerificationService(workspace.database, project_root=root)
    authorized = submit_check(writer, approve_rule(writer), FIRST_CHECK)
    reader = LocalVerificationService(workspace.database, project_root=root)
    assert reader.open_project().readiness.ready
    blocked = submit_check(writer, authorized, NEXT_CHECK, passed=False)
    assert not reader.check_readiness().ready
    assert_no_authorized_results(reader.get_state())
    assert reader.open_project() == blocked


def test_historical_replay_cannot_return_g2(tmp_path: Path) -> None:
    """Even byte-identical check results cannot resurrect a revoked grant."""
    writer = LocalVerificationService(tmp_path / _DATABASE)
    approved = approve_rule(writer)
    stale = LocalVerificationService(tmp_path / _DATABASE)
    assert stale.open_project() == approved
    authorized = submit_check(writer, approved, FIRST_CHECK)
    blocked = submit_check(writer, authorized, NEXT_CHECK, passed=False)
    with pytest.raises(RevisionConflictError):
        submit_check(stale, approved, FIRST_CHECK)
    assert_no_authorized_results(stale.get_state())
    assert stale.open_project() == blocked


@SVCs('invariant-clarification:SVC_CORE_APP_0003.2')
def test_native_reopen_ignores_demo_projection(workspace: Workspace) -> None:
    """Never refresh the Git index for old demo evidence after native opt-in."""
    service = workspace.service()
    demo = submit_check(service, approve_rule(service), FIRST_CHECK)
    stale = workspace.service()
    assert stale.open_project() == demo
    native = service.start_native_preparation(expected_revision=demo.session_revision)
    monitor = workspace.root / 'fixture-monitor'
    monitor.write_text('#!/bin/sh\necho ran > monitor-ran\n')
    monitor.chmod(S_IRWXU)
    workspace.git('config', 'core.fsmonitor', str(monitor))
    assert workspace.service().open_project() == native
    with pytest.raises(RevisionConflictError):
        submit_check(stale, demo, NEXT_CHECK)
    assert not (workspace.root / 'monitor-ran').exists()


def test_fresh_check_after_storage_outage(tmp_path: Path) -> None:
    """Revoke cached G2 on read failure without losing the last stored revision."""
    database = tmp_path / _DATABASE
    service = LocalVerificationService(database)
    approved = submit_check(service, approve_rule(service), FIRST_CHECK)
    backup = database.rename(tmp_path / 'offline.sqlite3')
    database.mkdir()
    blocked = service.get_state()
    assert_no_authorized_results(blocked)
    assert 'storage_unavailable' in {
        case.code for case in blocked.readiness.diagnostics
    }
    database.rmdir()
    backup.rename(database)
    assert service.get_state() == blocked
    assert submit_check(service, approved, NEXT_CHECK).readiness.ready


@SVCs('invariant-clarification:SVC_CORE_APP_0004.1')
def test_stale_revision_before_approval(tmp_path: Path) -> None:
    """A second writer invalidates even the first unanswered question."""
    database = tmp_path / _DATABASE
    reader = LocalVerificationService(database)
    opened = reader.open_project()
    approved = approve_rule(LocalVerificationService(database))
    stale = reader.get_state()
    assert 'stale_session' in {case.code for case in stale.readiness.diagnostics}
    with pytest.raises(RevisionConflictError):
        reader.apply_answer('reject', opened.session_revision)
    assert reader.open_project() == approved


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
def test_changed_demo_check_cannot_authorize(tmp_path: Path) -> None:
    """Recheck the SVC container at use, even after the initial schema validation."""
    service = LocalVerificationService(tmp_path / _DATABASE)
    approved = approve_rule(service)
    check = DemoPreparedCheckRequest.model_validate(prepared_check(approved))
    check.svc_ids = cast(list[str], dict.fromkeys(check.svc_ids))
    with pytest.raises(TypeError, match='svc_ids'):
        service.record_prepared_checks(
            [check],
            change_id=check.change_id,
            basis_id='basis-1',
            expected_revision=approved.session_revision,
        )
    assert service.get_state() == approved
