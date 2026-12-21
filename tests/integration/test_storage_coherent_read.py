"""Exercise revision-coherent project reads against real SQLite snapshots."""

import json
import sqlite3
from collections.abc import Callable
from contextlib import closing
from functools import partial
from pathlib import Path

import pytest
from tests.unit.fixtures import make_candidates, make_property, make_session

from invariant_clarification.domain.errors import StoredStateError
from invariant_clarification.domain.types import JsonObject
from invariant_clarification.persistence.sqlite import SessionStore
from invariant_clarification.session import ClarificationSession

_CHECKS = 'checks'
_REVISION = 'revision'


@pytest.fixture
def database(tmp_path: Path) -> Path:
    """Allow a concurrent commit while a reader still holds its snapshot."""
    path = tmp_path / 'state.sqlite3'
    with closing(sqlite3.connect(path)) as connection:
        connection.execute('PRAGMA journal_mode=WAL')
    return path


def _save_then_decode(
    writer: SessionStore,
    upcoming: ClarificationSession,
    decode: Callable[[JsonObject], ClarificationSession],
    payload: JsonObject,
) -> ClarificationSession:
    writer.save_snapshot(upcoming, {_CHECKS: 'new evidence'})
    return decode(payload)


def test_project_read_survives_concurrent_commit(
    database: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The read pairs the selected session with its pre-commit evidence."""
    store = SessionStore(database)
    session = make_session(make_property(), make_candidates())
    store.save_snapshot(session, {_CHECKS: 'existing evidence'})
    upcoming = session.draft()
    upcoming.advance_revision()
    monkeypatch.setattr(
        ClarificationSession,
        'from_dict',
        partial(
            _save_then_decode,
            SessionStore(database),
            upcoming,
            ClarificationSession.from_dict,
        ),
    )

    restored, snapshot = store.load_project(session.session_id)

    assert restored.revision == 0
    assert snapshot == {_REVISION: 0, _CHECKS: 'existing evidence'}
    assert store.load_artifacts(session.session_id) == {
        _REVISION: 1,
        _CHECKS: 'new evidence',
    }


def test_project_read_can_report_no_artifacts(database: Path) -> None:
    """A session-only save is distinct from a missing session."""
    store = SessionStore(database)
    session = make_session(make_property(), make_candidates())
    store.save(session)

    restored, snapshot = store.load_project(session.session_id)

    assert restored.session_id == session.session_id
    assert snapshot is None
    with pytest.raises(KeyError):
        store.load_project('missing-session')
    with pytest.raises(KeyError, match='unknown session'):
        store.load('missing-session')
    with pytest.raises(KeyError, match='unknown artifact revision'):
        store.load_artifacts(session.session_id)


def test_legacy_read_keeps_prior_native_snapshot(database: Path) -> None:
    """Keep the old native mode but never relabel its artifacts as current."""
    store = SessionStore(database)
    session = make_session(make_property(), make_candidates())
    store.save_snapshot(session, {'native_preparation': {}})
    session.advance_revision()
    store.save(session)
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute(
            'INSERT INTO project_artifact_revisions (session_id, revision, snapshot) '
            'VALUES (?, ?, ?)',
            (session.session_id, session.revision + 1, '{}'),
        )

    restored, snapshot = store.load_project(session.session_id)

    assert restored.revision == 1
    assert snapshot == {_REVISION: 0, 'native_preparation': {}}


@pytest.mark.parametrize(
    ('statement', 'payload'),
    [
        ('UPDATE session_revisions SET snapshot = ?', 'private-invalid-json'),
        ('UPDATE session_revisions SET snapshot = ?', '{}'),
        ('UPDATE project_artifact_revisions SET snapshot = ?', '["private-value"]'),
    ],
)
def test_project_read_reports_corruption(
    database: Path, statement: str, payload: str
) -> None:
    """Invalid durable input is not mistaken for a request or a missing row."""
    store = SessionStore(database)
    session = make_session(make_property(), make_candidates())
    store.save_snapshot(session, {})
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute(statement, (payload,))

    with pytest.raises(StoredStateError) as recorded:
        store.load_project(session.session_id)

    assert 'private-' not in str(recorded.value)


@pytest.mark.parametrize(
    'identity',
    [{'session_id': 'other-session'}, {_REVISION: 0}],
    ids=['wrong-session', 'wrong-revision'],
)
def test_latest_session_must_match_row(database: Path, identity: JsonObject) -> None:
    """Neither reader falls back to older state when the latest identity is wrong."""
    store = SessionStore(database)
    session = make_session(make_property(), make_candidates())
    store.save(session)
    session.advance_revision()
    store.save_snapshot(session, {})
    payload = json.dumps({**session.to_dict(), **identity})
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute(
            'UPDATE session_revisions SET snapshot = ? WHERE revision = ?',
            (payload, session.revision),
        )

    with pytest.raises(StoredStateError, match='invalid stored session snapshot'):
        store.load(session.session_id)
    with pytest.raises(StoredStateError, match='invalid stored session snapshot'):
        store.load_project(session.session_id)
