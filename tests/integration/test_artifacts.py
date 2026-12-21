"""Verify SQLite artifact revision persistence and service authorization gating."""

# flake8: noqa: WPS118, WPS210, WPS226, WPS420
import sqlite3
import sys
from contextlib import closing
from functools import partial
from pathlib import Path
from typing import cast

import pytest
from sqlalchemy import Connection
from tests.integration.artifact_fixtures import SOURCE_REVISION as _SOURCE_REVISION
from tests.integration.artifact_fixtures import artifact_payload as _artifact
from tests.integration.workspace_fixtures import (
    FIRST_CHECK,
    NEXT_CHECK,
    POINTER_PATH,
    Workspace,
    approve_rule,
    submit_check,
)

from invariant_clarification.domain.errors import (
    PersistenceConflictError,
    RevisionConflictError,
    StoredStateError,
)
from invariant_clarification.persistence.schema import MANAGED_REVISIONS, open_database
from invariant_clarification.service import LocalVerificationService
from invariant_clarification.service.artifacts import (
    ArtifactRecord,
    RevisionWrite,
    SQLiteArtifactRepository,
    WorkspaceArtifactRepository,
)

_ARTIFACT_FAILURE = 'artifact operation failed'
_REVISION_ERROR = 'positive revision'


def test_artifact_revision_records_named_ids_and_source_binding(
    tmp_path: Path,
) -> None:
    """Store each named artifact with its project and verification binding."""
    repository = SQLiteArtifactRepository(tmp_path / 'artifacts.sqlite3')

    records = repository.apply_revision(
        project_id='project-1',
        session_id='session-1',
        revision=1,
        expected_revision=0,
        source_verification_set_revision=_SOURCE_REVISION,
        artifacts={
            'requirement': _artifact('requirement', 'REQ-1'),
            'verification': _artifact('verification', 'VER-1'),
        },
    )

    assert {record.artifact_id for record in records} == {'REQ-1', 'VER-1'}
    assert all(record.project_id == 'project-1' for record in records)
    assert all(record.session_id == 'session-1' for record in records)
    assert all(
        record.source_verification_set_revision == _SOURCE_REVISION
        for record in records
    )
    assert {record.revision_id for record in records} == {
        'REQ-1:1',
        'VER-1:1',
    }


def test_excessive_artifact_nesting_is_rejected(tmp_path: Path) -> None:
    """Reject the entire write rather than leaking a Python recursion error."""
    repository = SQLiteArtifactRepository(tmp_path / 'deep.sqlite3')
    payload: dict[str, object] = {}
    for _ in range(sys.getrecursionlimit()):
        payload = {'child': payload}
    artifact = _artifact('requirement', 'REQ-1')
    artifact['payload'] = payload
    with pytest.raises(TypeError, match='JSON artifact payload required'):
        repository.apply_revision(
            project_id='project-1',
            session_id='session-1',
            revision=1,
            expected_revision=0,
            source_verification_set_revision=_SOURCE_REVISION,
            artifacts={'requirement': artifact},
        )
    with pytest.raises(KeyError):
        repository.load_latest(project_id='project-1', session_id='session-1')


def test_artifact_payload_is_detached_and_immutable(tmp_path: Path) -> None:
    """Keep nested revision data immutable without changing JSON equality or retries."""
    repository = SQLiteArtifactRepository(tmp_path / 'artifacts.sqlite3')
    entries = [{'key': 'original'}]
    apply = partial(
        repository.apply_revision,
        project_id='project-1',
        session_id='session-1',
        revision=1,
        expected_revision=0,
        source_verification_set_revision=_SOURCE_REVISION,
    )
    artifact = _artifact('requirement', 'REQ-1')
    artifact['payload'] = {'entries': entries}
    records = apply(artifacts={'requirement': artifact})
    entries[0]['key'] = 'edited after storage'
    assert records[0].payload == {'entries': [{'key': 'original'}]}
    restored = repository.load_latest(project_id='project-1', session_id='session-1')
    nested = cast(list[dict[str, str]], restored[0].payload['entries'])
    with pytest.raises(TypeError):
        nested[0]['key'] = 'edited after load'
    with pytest.raises(TypeError):
        nested.append({'key': 'extra'})
    artifact['payload'] = {'entries': [{'key': 'original'}]}
    assert apply(artifacts={'requirement': artifact}) == records


def test_relative_database_is_bound_before_first_access(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Persist to the configured path after the embedding process changes directory."""
    monkeypatch.chdir(tmp_path)
    repository = SQLiteArtifactRepository('artifacts.sqlite3')
    other = tmp_path / 'other'
    other.mkdir()
    monkeypatch.chdir(other)

    records = repository.apply_revision(
        project_id='project-1',
        session_id='session-1',
        revision=1,
        expected_revision=0,
        source_verification_set_revision=_SOURCE_REVISION,
        artifacts={'requirement': _artifact('requirement', 'REQ-1')},
    )

    assert repository.database_path == tmp_path / 'artifacts.sqlite3'
    assert not (other / 'artifacts.sqlite3').exists()
    assert (
        SQLiteArtifactRepository(repository.database_path).load_latest(
            project_id='project-1',
            session_id='session-1',
        )
        == records
    )


def test_artifact_revision_rolls_back_with_caller_transaction(tmp_path: Path) -> None:
    """Apply against the caller's connection without making its rows durable."""
    database = tmp_path / 'artifacts.sqlite3'
    repository = SQLiteArtifactRepository(database)
    engine = open_database(database, MANAGED_REVISIONS)
    with engine.connect() as connection:
        connection.exec_driver_sql('BEGIN IMMEDIATE')
        stored = repository.apply_in_transaction(
            connection,
            project_id='project-1',
            session_id='session-1',
            revision=1,
            expected_revision=0,
            source_verification_set_revision=_SOURCE_REVISION,
            artifacts={'requirement': _artifact('requirement', 'REQ-1')},
        )
        assert stored[0].revision_id == 'REQ-1:1'
        connection.rollback()

    with pytest.raises(KeyError, match='unknown managed artifact revision'):
        repository.load_latest(project_id='project-1', session_id='session-1')


@pytest.mark.parametrize('transactional', [False, True])
@pytest.mark.parametrize('revisions', [(True, _SOURCE_REVISION), (1, True)])
def test_sqlite_rejects_boolean_revisions(
    tmp_path: Path, revisions: tuple[int, int], *, transactional: bool
) -> None:
    """Reject booleans without persisting artifacts in either SQLite write path."""
    database = tmp_path / 'artifacts.sqlite3'
    repository = SQLiteArtifactRepository(database)
    fields = RevisionWrite(
        project_id='project-1',
        session_id='session-1',
        revision=revisions[0],
        expected_revision=0,
        source_verification_set_revision=revisions[1],
        artifacts={'requirement': _artifact('requirement', 'REQ-1')},
    )
    if transactional:
        engine = open_database(database, MANAGED_REVISIONS)
        with (
            engine.begin() as connection,
            pytest.raises(ValueError, match=_REVISION_ERROR),
        ):
            repository.apply_in_transaction(connection, **fields)
    else:
        with pytest.raises(ValueError, match=_REVISION_ERROR):
            repository.apply_revision(**fields)
        assert not database.exists()

    with pytest.raises(KeyError):
        repository.load_latest(project_id='project-1', session_id='session-1')


@pytest.mark.parametrize('revisions', [(True, _SOURCE_REVISION), (1, True)])
def test_workspace_rejects_boolean_revisions(
    workspace: Workspace, revisions: tuple[int, int]
) -> None:
    """Reject booleans before changing Git HEAD, the projection or SQLite."""
    repository = WorkspaceArtifactRepository(
        workspace.root, sqlite_path=workspace.database
    )
    baseline = workspace.head

    with pytest.raises(ValueError, match=_REVISION_ERROR):
        repository.apply_revision(
            project_id='project-1',
            session_id='session-1',
            revision=revisions[0],
            expected_revision=0,
            source_verification_set_revision=revisions[1],
            artifacts={'requirement': _artifact('requirement', 'REQ-1')},
        )

    assert workspace.head == baseline
    assert not (workspace.root / POINTER_PATH).exists()
    assert not workspace.database.exists()


@pytest.mark.parametrize(
    ('statement', 'stored_value', 'cause'),
    [
        (
            'UPDATE managed_artifact_revisions SET payload = ?',
            'private-invalid',
            ValueError,
        ),
        ('UPDATE managed_artifact_revisions SET payload = ?', '[]', TypeError),
        (
            'UPDATE managed_artifact_revisions SET revision = ?',
            'private-invalid',
            ValueError,
        ),
        (
            (
                'UPDATE managed_artifact_revisions SET '
                'source_verification_set_revision = ?'
            ),
            1.25,
            ValueError,
        ),
        (
            (
                'UPDATE managed_artifact_revisions SET '
                'source_verification_set_revision = ? '
                "WHERE kind = 'requirement'"
            ),
            999,
            None,
        ),
    ],
)
def test_project_restore_reports_corrupt_managed_rows(
    tmp_path: Path,
    statement: str,
    stored_value: object,
    cause: type[Exception] | None,
) -> None:
    """A valid session with corrupt artifacts fails as damaged stored state."""
    database = tmp_path / 'service.sqlite3'
    service = LocalVerificationService(database)
    prepared = submit_check(service, approve_rule(service), FIRST_CHECK)
    assert prepared.authorization is not None
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute(statement, (stored_value,))

    with pytest.raises(StoredStateError) as recorded:
        LocalVerificationService(database).open_project()

    assert isinstance(recorded.value.__cause__, cause or type(None))
    assert 'private-invalid' not in str(recorded.value)


def test_artifact_revision_rejects_stale_and_conflicting_reapplication(
    tmp_path: Path,
) -> None:
    """Reject stale writes but accept an identical immutable retry."""
    repository = SQLiteArtifactRepository(tmp_path / 'artifacts.sqlite3')
    artifacts = {'requirement': _artifact('requirement', 'REQ-1')}
    stored = repository.apply_revision(
        project_id='project-1',
        session_id='session-1',
        revision=1,
        expected_revision=0,
        source_verification_set_revision=_SOURCE_REVISION,
        artifacts=artifacts,
    )

    assert (
        repository.apply_revision(
            project_id='project-1',
            session_id='session-1',
            revision=1,
            expected_revision=0,
            source_verification_set_revision=_SOURCE_REVISION,
            artifacts=artifacts,
        )
        == stored
    )
    with pytest.raises(PersistenceConflictError):
        repository.apply_revision(
            project_id='project-1',
            session_id='session-1',
            revision=2,
            expected_revision=0,
            source_verification_set_revision=8,
            artifacts=artifacts,
        )
    with pytest.raises(PersistenceConflictError):
        repository.apply_revision(
            project_id='project-1',
            session_id='session-1',
            revision=1,
            expected_revision=0,
            source_verification_set_revision=_SOURCE_REVISION,
            artifacts={
                'requirement': _artifact('requirement', 'REQ-1-different'),
            },
        )


class _FailingArtifactRepository(SQLiteArtifactRepository):
    """Reject managed artifact application to prove G2 remains blocked."""

    def apply_in_transaction(
        self, connection: Connection, **kwargs: object
    ) -> tuple[ArtifactRecord, ...]:
        del connection, kwargs
        raise RuntimeError(_ARTIFACT_FAILURE)


def test_stale_check_cannot_reach_external_publication(tmp_path: Path) -> None:
    """Report a stale session before the external adapter can attempt any write."""
    database = tmp_path / 'service.sqlite3'
    writer = LocalVerificationService(database)
    approved = approve_rule(writer)
    stale = LocalVerificationService(database, _FailingArtifactRepository(database))
    assert stale.open_project() == approved
    revoked = submit_check(writer, approved, FIRST_CHECK, passed=False)
    with pytest.raises(RevisionConflictError):
        submit_check(stale, approved, NEXT_CHECK)
    assert stale.open_project() == revoked


def test_g2_requires_successful_artifact_operation(tmp_path: Path) -> None:
    """Do not persist authorization when managed artifacts cannot apply."""
    database = tmp_path / 'service.sqlite3'
    service = LocalVerificationService(
        database, artifact_repository=_FailingArtifactRepository(database)
    )
    opened = service.open_project()
    question_id = opened.current_question.question_id
    answered = service.apply_answer('accept', opened.session_revision, question_id)

    approved = service.approve_rule(
        'C2',
        answered.session_revision,
        scope='one list operation',
        source='user',
        basis='selected duplicate-removal interpretation',
        question_id=question_id,
    )
    assert approved.authorization is None
    requirement = approved.verification_set
    with pytest.raises(RuntimeError, match='artifact operation failed'):
        service.record_prepared_checks(
            [
                {
                    'check_id': 'check-1',
                    'change_id': 'change-1',
                    'scope': requirement.property.scope,
                    'requirement_id': requirement.requirement_id,
                    'revision': requirement.revision,
                    'svc_ids': requirement.svc_ids,
                    'passed': True,
                },
            ],
            change_id='change-1',
            basis_id='basis-1',
            expected_revision=approved.session_revision,
        )

    assert service.get_state().authorization is None
    assert LocalVerificationService(database).open_project() == approved
