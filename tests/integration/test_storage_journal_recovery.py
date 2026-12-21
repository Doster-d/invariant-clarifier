"""Verify recovery and safe finalization of durable workspace intents."""

import json
import sqlite3
from collections.abc import Mapping
from contextlib import closing
from pathlib import Path

import pytest
from tests.unit.fixtures import (
    make_candidates,
    make_observations,
    make_property,
    make_session,
)

from invariant_clarification.domain.errors import (
    PersistenceConflictError,
    WorkspaceReconciliationError,
)
from invariant_clarification.persistence.sqlite import (
    SessionStore,
    WorkspaceWriteJournal,
)
from invariant_clarification.session import ClarificationSession

_DATABASE = 'state.sqlite3'
_BASE = (0, 'original-base')
_COMMIT = 'original-commit'
_SESSION_DIFFERS = 'session differs'
_WORKSPACE_COMMIT = 'workspace_commit_id'


def _prepare_write(
    database: Path, commit: str | None, *, with_history: bool = False
) -> tuple[SessionStore, WorkspaceWriteJournal, ClarificationSession]:
    store = SessionStore(database)
    session = make_session(make_property(), make_candidates())
    store.save(session)
    if with_history:
        session.select_question(make_observations())
    else:
        session.advance_revision()
    journal = WorkspaceWriteJournal(store.database)
    pending = journal.begin(session, {}, source_revision=0, base=_BASE)
    if commit is not None:
        assert pending.operation_id is not None
        journal.start_publication(session.session_id, pending.operation_id)
        journal.bind_commit(session.session_id, pending.operation_id, commit)
    return store, journal, session


def _change_pending_session(database: Path, session_id: str, payload: str) -> None:
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute(
            'UPDATE pending_workspace_writes SET session_snapshot = ? '
            'WHERE session_id = ?',
            (payload, session_id),
        )


def _omit_pending_history(store: SessionStore, session: ClarificationSession) -> None:
    snapshot = dict(session.to_dict())
    snapshot.pop('evaluated_observations')
    snapshot.pop('source_references')
    _change_pending_session(
        store.database.path, session.session_id, json.dumps(snapshot, sort_keys=True)
    )


@pytest.mark.parametrize('commit', [None, _COMMIT])
def test_legacy_intent_keeps_original_binding(
    tmp_path: Path, commit: str | None
) -> None:
    """Preserve old bound writes but block legacy writes that cannot prove a commit."""
    store, _, session = _prepare_write(tmp_path / _DATABASE, commit)
    _omit_pending_history(store, session)
    with closing(sqlite3.connect(store.database.path)) as connection, connection:
        connection.execute('DELETE FROM pending_workspace_write_operations')

    restarted = WorkspaceWriteJournal(store.database.path)
    if commit is None:
        with pytest.raises(WorkspaceReconciliationError):
            restarted.begin(session, {}, source_revision=0, base=None)
        assert restarted.is_pending(session.session_id)
        return

    recovered = restarted.begin(session, {}, source_revision=0, base=(0, 'new-base'))
    assert (recovered.bound_commit, recovered.base_commit) == (commit, 'original-base')
    store.save_snapshot(session, {}, workspace_commit_id=commit, expected_revision=0)
    assert not restarted.is_pending(session.session_id)
    assert store.revisions(session.session_id) == (0, 1)
    assert store.load_artifacts(session.session_id)[_WORKSPACE_COMMIT] == commit


@pytest.mark.parametrize('commit', [None, _COMMIT])
def test_omitted_history_cannot_change_intent(
    tmp_path: Path, commit: str | None
) -> None:
    """Unbound intents require exact bytes; bound intents cannot lose real history."""
    store, journal, session = _prepare_write(
        tmp_path / _DATABASE, commit, with_history=commit is not None
    )
    _omit_pending_history(store, session)

    with pytest.raises(PersistenceConflictError, match='does not match pending intent'):
        journal.begin(session, {}, source_revision=0, base=None)
    if commit is not None:
        with pytest.raises(PersistenceConflictError, match=_SESSION_DIFFERS):
            store.save_snapshot(
                session, {}, workspace_commit_id=commit, expected_revision=0
            )
    assert journal.is_pending(session.session_id)
    assert store.revisions(session.session_id) == (0,)


@pytest.mark.parametrize(
    ('artifacts', 'commit', 'message'),
    [
        ({'checks': 'different'}, _COMMIT, 'artifacts differ'),
        ({}, 'other', 'commit differs'),
    ],
    ids=['different-artifacts', 'different-commit'],
)
def test_finalize_requires_bound_intent(
    tmp_path: Path, artifacts: Mapping[str, object], commit: str, message: str
) -> None:
    """A rejected finalization leaves the verified publication available for retry."""
    store, journal, session = _prepare_write(tmp_path / _DATABASE, _COMMIT)

    with pytest.raises(PersistenceConflictError, match=message):
        store.save_snapshot(
            session, artifacts, workspace_commit_id=commit, expected_revision=0
        )

    assert journal.is_pending(session.session_id)
    assert store.revisions(session.session_id) == (0,)
    store.save_snapshot(session, {}, workspace_commit_id=_COMMIT, expected_revision=0)
    assert not journal.is_pending(session.session_id)
    assert store.load_artifacts(session.session_id) == {
        'revision': 1,
        _WORKSPACE_COMMIT: _COMMIT,
    }


def test_finalize_rejects_corrupt_bound_session(tmp_path: Path) -> None:
    """Corrupt intent bytes block finalization until the valid binding is restored."""
    database = tmp_path / _DATABASE
    store, journal, session = _prepare_write(database, _COMMIT)
    _change_pending_session(database, session.session_id, 'invalid stored JSON')

    with pytest.raises(PersistenceConflictError, match=_SESSION_DIFFERS):
        store.save_snapshot(
            session, {}, workspace_commit_id=_COMMIT, expected_revision=0
        )

    assert journal.is_pending(session.session_id)
    assert store.revisions(session.session_id) == (0,)
    _change_pending_session(
        database, session.session_id, json.dumps(session.to_dict(), sort_keys=True)
    )
    store.save_snapshot(session, {}, workspace_commit_id=_COMMIT, expected_revision=0)
    assert not journal.is_pending(session.session_id)
    assert store.load(session.session_id).revision == 1
