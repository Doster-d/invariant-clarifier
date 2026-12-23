"""Verify that reopening G2 requires the whole published revision, not just a grant."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.integration import workspace_fixtures as fixtures
from tests.integration.workspace_expectations import (
    assert_g2,
    assert_local_restart,
    assert_no_authorized_results,
)

from invariant_clarification.service import LocalVerificationService, StateResponse

_CHECKS = 'prepared_checks'
_GRANT = 'authorization'
_DISPUTED_ID = 'private-id'


def _issue(database: Path) -> StateResponse:
    service = LocalVerificationService(database)
    check_ids = (fixtures.FIRST_CHECK, 'scope-check')
    issued = fixtures.submit_check(service, fixtures.approve_rule(service), *check_ids)
    assert_g2(issued, *check_ids)
    return issued


@pytest.mark.parametrize(
    'statement',
    [
        pytest.param('DELETE FROM managed_artifact_revisions', id='all-missing'),
        pytest.param(
            "DELETE FROM managed_artifact_revisions WHERE kind = 'verification'",
            id='missing-verification',
        ),
        pytest.param(
            'UPDATE managed_artifact_revisions '
            "SET status = 'blocked' WHERE kind = 'change'",
            id='uncommitted-change',
        ),
        pytest.param(
            'UPDATE managed_artifact_revisions '
            "SET artifact_id = 'different' WHERE kind = 'decision'",
            id='different-decision',
        ),
        pytest.param(
            'UPDATE managed_artifact_revisions '
            "SET payload = json_set(payload, '$.scope', 'other') "
            "WHERE kind = 'requirement'",
            id='different-scope',
        ),
        pytest.param(
            'UPDATE managed_artifact_revisions '
            "SET payload = json_set(payload, '$.prepared_checks[0].passed', 1) "
            "WHERE kind = 'authorization'",
            id='integer-not-boolean',
        ),
        pytest.param(
            'UPDATE managed_artifact_revisions '
            "SET payload = json_remove(payload, '$.prepared_checks[1]') "
            "WHERE kind = 'authorization'",
            id='truncated-check-list',
        ),
        pytest.param(
            'UPDATE managed_artifact_revisions '
            "SET payload = json_remove(payload, '$.prepared_checks[0].scope') "
            "WHERE kind = 'authorization'",
            id='missing-check-scope',
        ),
    ],
)
@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')  # noqa: WPS226
def test_inconsistent_publication_blocks_g2(tmp_path: Path, statement: str) -> None:
    """Reject partial, mistyped or mismatched managed records across a restart."""
    database = tmp_path / 'publication.sqlite3'
    _issue(database)
    with closing(sqlite3.connect(database)) as connection, connection:
        assert connection.execute(statement).rowcount > 0

    service = LocalVerificationService(database)
    blocked = service.open_project()
    assert_no_authorized_results(blocked)
    assert 'invalid_managed_artifacts' in {
        entry.code for entry in blocked.readiness.diagnostics
    }
    repaired = fixtures.submit_check(service, blocked, fixtures.NEXT_CHECK)
    assert_g2(repaired, fixtures.NEXT_CHECK)
    assert_local_restart(database, repaired)


def _damage_checks(
    database: Path, damage: dict[str, object] | None, *, dispute_check: bool
) -> None:
    with closing(sqlite3.connect(database)) as connection, connection:
        row = connection.execute(
            'SELECT revision, snapshot FROM project_artifact_revisions '
            'ORDER BY revision DESC LIMIT 1'
        ).fetchone()
        snapshot = json.loads(row[1])
        if dispute_check:
            snapshot[_CHECKS][0].update(check_id=_DISPUTED_ID, passed=False)
        if damage is None:
            snapshot.pop(_GRANT)
        else:
            snapshot.update(damage)
        connection.execute(
            'UPDATE project_artifact_revisions SET snapshot = ? WHERE revision = ?',
            (json.dumps(snapshot), row[0]),
        )


@pytest.mark.parametrize(
    ('damage', 'dispute_check'),
    [
        pytest.param(None, False, id='missing-grant'),
        pytest.param({_GRANT: None}, False, id='null-grant'),
        pytest.param({_GRANT: []}, False, id='malformed-grant'),
        pytest.param({_GRANT: {}}, False, id='empty-grant-record'),
        pytest.param({'change': None}, False, id='missing-change'),
        pytest.param({_CHECKS: {}}, False, id='not-a-list'),
        pytest.param({_CHECKS: [_DISPUTED_ID]}, False, id='invalid-record'),
        pytest.param({_CHECKS: []}, False, id='no-checks'),
        pytest.param({}, True, id='contradictory-check'),
        pytest.param(None, True, id='missing-grant-and-disputed-check'),
        pytest.param({_GRANT: None}, True, id='null-grant-and-disputed-check'),
        pytest.param({_GRANT: []}, True, id='bad-grant-and-disputed-check'),
    ],
)
@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
def test_resubmission_repairs_damaged_checks(
    tmp_path: Path, damage: dict[str, object] | None, *, dispute_check: bool
) -> None:
    """Reject invalid evidence without displaying it as an actual check failure."""
    database = tmp_path / 'checks.sqlite3'
    _issue(database)
    _damage_checks(database, damage, dispute_check=dispute_check)
    service = LocalVerificationService(database)
    reopened = service.open_project()
    assert_no_authorized_results(reopened)
    assert 'invalid_prepared_checks' in {
        entry.code for entry in service.check_readiness().diagnostics
    }
    assert _DISPUTED_ID not in reopened.model_dump_json()

    repaired = fixtures.submit_check(service, reopened, fixtures.NEXT_CHECK)
    assert_g2(repaired, fixtures.NEXT_CHECK)
    assert_local_restart(database, repaired)


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
def test_later_failure_supersedes_older_grant(tmp_path: Path) -> None:
    """Preserve the actual diagnostic when only a previous revision had G2."""
    database = tmp_path / 'recheck.sqlite3'
    service = LocalVerificationService(database)
    issued = fixtures.submit_check(
        service, fixtures.approve_rule(service), fixtures.FIRST_CHECK
    )
    assert_g2(issued, fixtures.FIRST_CHECK)
    failed = fixtures.submit_check(service, issued, fixtures.NEXT_CHECK, passed=False)
    reopened = LocalVerificationService(database).open_project()
    assert_no_authorized_results(reopened)
    assert reopened.readiness == failed.readiness
    assert any(
        entry.code == 'prepared_check_failed' and fixtures.NEXT_CHECK in entry.message
        for entry in reopened.readiness.diagnostics
    )


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
def test_missing_grant_hides_disputed_id(
    workspace: fixtures.Workspace,
) -> None:
    """Withhold invalid evidence even when the caller can open only the database."""
    service = workspace.service()
    issued = fixtures.submit_check(
        service, fixtures.approve_rule(service), fixtures.FIRST_CHECK
    )
    assert_g2(issued, fixtures.FIRST_CHECK)
    _damage_checks(workspace.database, None, dispute_check=True)

    for reader in (workspace.service(), LocalVerificationService(workspace.database)):
        reopened = reader.open_project()
        assert_no_authorized_results(reopened)
        assert 'invalid_prepared_checks' in {
            entry.code for entry in reopened.readiness.diagnostics
        }
        assert _DISPUTED_ID not in reopened.model_dump_json()


@pytest.mark.parametrize(
    ('payload', 'error', 'message'),
    [
        ('[]', ValueError, 'prepared checks required'),
        ('[null]', TypeError, 'prepared check mapping required'),
    ],
)
@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
def test_invalid_checks_preserve_existing_grant(
    tmp_path: Path, payload: str, error: type[Exception], message: str
) -> None:
    """A rejected request cannot revoke the last committed approval."""
    database = tmp_path / 'resubmission.sqlite3'
    issued = _issue(database)
    service = LocalVerificationService(database)
    approved = service.open_project()
    assert approved == issued
    with pytest.raises(error, match=message):
        service.record_prepared_checks(
            json.loads(payload),
            change_id=fixtures.CHANGE_ID,
            basis_id=fixtures.BASIS_ID,
            expected_revision=approved.session_revision,
        )
    assert_local_restart(database, approved)
