"""Exercise managed artifact identity, validation, and history in SQLite."""

import sqlite3
from collections.abc import Mapping
from contextlib import closing
from functools import partial
from pathlib import Path
from typing import cast

import pytest
from tests.integration.artifact_fixtures import artifact_payload

from invariant_clarification.domain.errors import (
    PersistenceConflictError,
    StoredStateError,
)
from invariant_clarification.persistence.artifacts import SQLiteArtifactRepository

_PROJECT = 'project-1'
_SESSION = 'session-1'
_DATABASE = 'artifacts.sqlite3'
_REQUIREMENT = 'requirement'
_VERIFICATION = 'verification'
_REQ_ID = 'REQ-1'
_VER_ID = 'VER-1'
_STATUS = 'committed'


@pytest.mark.parametrize(
    ('project_id', 'session_id'),
    [('', _SESSION), (_PROJECT, '')],
    ids=['missing-project', 'missing-session'],
)
def test_revision_requires_a_scope(
    tmp_path: Path, project_id: str, session_id: str
) -> None:
    """A revision cannot create rows under a missing project or session."""
    repository = SQLiteArtifactRepository(tmp_path / _DATABASE)
    with pytest.raises(ValueError, match='project and session identifiers required'):
        repository.apply_revision(
            project_id=project_id,
            session_id=session_id,
            revision=1,
            expected_revision=0,
            source_verification_set_revision=1,
            artifacts={_REQUIREMENT: artifact_payload(_REQUIREMENT, _REQ_ID)},
        )
    with pytest.raises(KeyError):
        repository.load_latest(project_id=project_id, session_id=session_id)


@pytest.mark.parametrize(
    ('artifacts', 'error', 'message'),
    [
        pytest.param({}, ValueError, 'records required', id='empty'),
        pytest.param(
            {
                _REQUIREMENT: artifact_payload(_REQUIREMENT, _REQ_ID),
                _VERIFICATION: artifact_payload(_VERIFICATION, _REQ_ID),
            },
            ValueError,
            'identifiers must be unique',
            id='duplicate-id',
        ),
        pytest.param(
            {'other': artifact_payload('other', _REQ_ID)},
            ValueError,
            'unsupported artifact kind',
            id='unknown-kind',
        ),
        pytest.param(
            {_REQUIREMENT: None},
            TypeError,
            'record mapping required',
            id='record-shape',
        ),
        pytest.param(
            {_REQUIREMENT: {'artifact_id': '', 'status': _STATUS, 'payload': {}}},
            ValueError,
            'identifier required',
            id='missing-id',
        ),
        pytest.param(
            {_REQUIREMENT: {'artifact_id': _REQ_ID, 'payload': {}}},
            ValueError,
            'status required',
            id='missing-status',
        ),
        pytest.param(
            {_REQUIREMENT: {'artifact_id': _REQ_ID, 'status': _STATUS, 'payload': []}},
            TypeError,
            'payload mapping required',
            id='payload-shape',
        ),
    ],
)
def test_rejected_shape_leaves_revision_available(
    tmp_path: Path, artifacts: dict[str, object], error: type[Exception], message: str
) -> None:
    """Reject the entire bad write and let a corrected submission use its revision."""
    repository = SQLiteArtifactRepository(tmp_path / _DATABASE)
    apply = partial(
        repository.apply_revision,
        project_id=_PROJECT,
        session_id=_SESSION,
        revision=1,
        expected_revision=0,
        source_verification_set_revision=1,
    )
    invalid = cast(Mapping[str, Mapping[str, object]], artifacts)
    with pytest.raises(error, match=message):
        apply(artifacts=invalid)
    with pytest.raises(KeyError):
        repository.load_latest(project_id=_PROJECT, session_id=_SESSION)

    apply(artifacts={_REQUIREMENT: artifact_payload(_REQUIREMENT, _REQ_ID)})

    records = repository.load_latest(project_id=_PROJECT, session_id=_SESSION)
    assert [record.revision_id for record in records] == ['REQ-1:1']


@pytest.mark.parametrize(
    ('kind', 'message'),
    [(_REQUIREMENT, 'duplicate stored artifact kind'), ('other', 'unsupported stored')],
    ids=['duplicate-kind', 'unknown-kind'],
)
def test_ambiguous_stored_kinds_fail_closed(
    tmp_path: Path, kind: str, message: str
) -> None:
    """Reject a revision whose durable rows no longer identify distinct known kinds."""
    database = tmp_path / _DATABASE
    repository = SQLiteArtifactRepository(database)
    repository.apply_revision(
        project_id=_PROJECT,
        session_id=_SESSION,
        revision=1,
        expected_revision=0,
        source_verification_set_revision=1,
        artifacts={
            _REQUIREMENT: artifact_payload(_REQUIREMENT, _REQ_ID),
            _VERIFICATION: artifact_payload(_VERIFICATION, _VER_ID),
        },
    )
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute(
            'UPDATE managed_artifact_revisions SET kind = ? WHERE artifact_id = ?',
            (kind, _VER_ID),
        )

    with pytest.raises(StoredStateError, match=message):
        repository.load_latest(project_id=_PROJECT, session_id=_SESSION)


def test_latest_scoped_revision_survives_stale(tmp_path: Path) -> None:
    """A historical write cannot replace the latest records for this scope."""
    repository = SQLiteArtifactRepository(tmp_path / _DATABASE)
    apply = partial(repository.apply_revision, source_verification_set_revision=1)
    artifacts = {_REQUIREMENT: artifact_payload(_REQUIREMENT, _REQ_ID)}
    apply(
        project_id=_PROJECT,
        session_id=_SESSION,
        revision=1,
        expected_revision=0,
        artifacts=artifacts,
    )
    apply(
        project_id=_PROJECT,
        session_id=_SESSION,
        revision=2,
        expected_revision=1,
        artifacts={_VERIFICATION: artifact_payload(_VERIFICATION, _VER_ID)},
    )
    apply(
        project_id='other-project',
        session_id=_SESSION,
        revision=3,
        expected_revision=0,
        artifacts=artifacts,
    )
    apply(
        project_id=_PROJECT,
        session_id='other-session',
        revision=4,
        expected_revision=0,
        artifacts=artifacts,
    )

    with pytest.raises(PersistenceConflictError, match='stale artifact revision'):
        apply(
            project_id=_PROJECT,
            session_id=_SESSION,
            revision=1,
            expected_revision=2,
            artifacts=artifacts,
        )

    records = SQLiteArtifactRepository(repository.database_path).load_latest(
        project_id=_PROJECT, session_id=_SESSION
    )
    assert [record.revision_id for record in records] == ['VER-1:2']
    assert records[0].payload == {'id': _VER_ID}
