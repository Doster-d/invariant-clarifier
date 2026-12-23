"""Verify service recovery through its SQLite storage boundary."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from sqlalchemy.exc import IntegrityError
from tests.integration.workspace_expectations import (
    assert_g2,
    assert_no_authorized_results,
)
from tests.integration.workspace_fixtures import (
    FIRST_CHECK,
    NEXT_CHECK,
    SQLITE_FAILURE,
    approve_rule,
    reject_sqlite_write,
    submit_check,
)

from invariant_clarification.persistence.artifacts import SQLiteArtifactRepository
from invariant_clarification.persistence.sqlite import SessionStore
from invariant_clarification.service import LocalVerificationService, StateResponse

_DATABASE = 'state.sqlite3'
_VERIFICATION_SET = 'verification_set'


@pytest.mark.parametrize('injected', [False, True])
def test_failed_publish_can_retry(tmp_path: Path, *, injected: bool) -> None:
    """A failed SQLite-only publication leaves the same revision open for retry."""
    database = tmp_path / _DATABASE
    repository = SQLiteArtifactRepository(database) if injected else None
    service = LocalVerificationService(database, repository)
    approved = approve_rule(service)

    with (
        reject_sqlite_write(database, 'INSERT ON session_revisions'),
        pytest.raises(IntegrityError, match=SQLITE_FAILURE),
    ):
        submit_check(service, approved, FIRST_CHECK)

    reopened = LocalVerificationService(database).open_project()
    assert reopened.session_revision == approved.session_revision
    assert_no_authorized_results(reopened)
    with pytest.raises(KeyError, match='unknown managed artifact revision'):
        SQLiteArtifactRepository(database).load_latest(
            project_id=approved.project_id,
            session_id=approved.session_id,
        )
    assert_g2(submit_check(service, approved, NEXT_CHECK), NEXT_CHECK)


def test_local_sqlite_requires_shared_database(tmp_path: Path) -> None:
    """A second database cannot roll back managed records with a session insert."""
    repository = SQLiteArtifactRepository(tmp_path / 'separate.sqlite3')
    with pytest.raises(ValueError, match='share the session database'):
        LocalVerificationService(tmp_path / _DATABASE, repository)


def test_ambiguous_store_cannot_open_project(tmp_path: Path) -> None:
    """Reject two publication targets before initializing either session store."""
    database = tmp_path / _DATABASE
    repository = SQLiteArtifactRepository(tmp_path / 'outside.sqlite3')
    with pytest.raises(ValueError, match='choose artifact repository or project root'):
        LocalVerificationService(database, repository, project_root=tmp_path)
    assert not database.exists()


def test_relative_reader_keeps_database_binding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A relative artifact reader still finds existing data after a directory change."""
    service = LocalVerificationService(tmp_path / _DATABASE)
    published = submit_check(service, approve_rule(service), FIRST_CHECK)
    elsewhere = tmp_path / 'elsewhere'
    elsewhere.mkdir()
    monkeypatch.chdir(tmp_path)
    repository = SQLiteArtifactRepository(_DATABASE)
    monkeypatch.chdir(elsewhere)

    records = repository.load_latest(
        project_id=published.project_id, session_id=published.session_id
    )
    assert {record.revision for record in records} == {published.artifact_revision}
    assert not (elsewhere / _DATABASE).exists()


def _approve_alternate_demo_rule(
    database: Path, approved: StateResponse
) -> StateResponse:
    service = LocalVerificationService(database)
    opened = service.open_project(approved.project_id, 'alternate-demo')
    answered = service.apply_answer('reject', opened.session_revision)
    return service.approve_rule(
        'C1',
        answered.session_revision,
        scope=approved.property_spec.scope,
        source='user',
        basis='keep one copy of each value',
    )


def _replace_stored_verification(
    database: Path, approved: StateResponse, alternate: StateResponse
) -> None:
    store = SessionStore(database)
    snapshot = store.load_artifacts(approved.session_id)
    snapshot[_VERIFICATION_SET] = store.load_artifacts(alternate.session_id)[
        _VERIFICATION_SET
    ]
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute(
            'UPDATE project_artifact_revisions SET snapshot = ? '
            'WHERE session_id = ? AND revision = ?',
            (json.dumps(snapshot), approved.session_id, approved.session_revision),
        )


@SVCs(
    'invariant-clarification:SVC_CORE_APP_0001.4',
    'invariant-clarification:SVC_CORE_APP_0003.2',
)
def test_demo_restores_only_the_approved_rule(tmp_path: Path) -> None:
    """A valid verification set for the other interpretation cannot replace approval."""
    database = tmp_path / _DATABASE
    approved = approve_rule(LocalVerificationService(database))
    alternate = _approve_alternate_demo_rule(database, approved)
    assert (
        alternate.verification_set.requirement_revision.predicate_expression
        != approved.verification_set.requirement_revision.predicate_expression
    )
    _replace_stored_verification(database, approved, alternate)

    reopened = LocalVerificationService(database)
    reopened.open_project()
    authorized = submit_check(reopened, approved, FIRST_CHECK)

    assert_g2(authorized, FIRST_CHECK)
    assert authorized.authorization is not None
    assert authorized.authorization.requirement_revisions == [
        approved.verification_set.requirement_revision,
    ]
