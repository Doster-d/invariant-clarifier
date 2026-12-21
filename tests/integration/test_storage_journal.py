"""Verify workspace intent reservation and publication claims in SQLite."""

import json
from pathlib import Path

import pytest
from tests.unit.fixtures import (
    make_candidates,
    make_property,
    make_session,
)

from invariant_clarification.domain.errors import (
    PersistenceConflictError,
    RevisionConflictError,
)
from invariant_clarification.persistence.sqlite import (
    SessionStore,
    WorkspaceWriteJournal,
)
from invariant_clarification.session import ClarificationSession

_DATABASE = 'state.sqlite3'
_BASE = (0, 'original-base')


def _store_session(database: Path) -> ClarificationSession:
    store = SessionStore(database)
    session = make_session(make_property(), make_candidates())
    store.save(session)
    return session


@pytest.fixture
def journal_path(tmp_path: Path) -> Path:
    """Return a separate journal database for each claim scenario."""
    return tmp_path / _DATABASE


@pytest.mark.parametrize('published', [False, True])
def test_only_release_unstarted_intent(journal_path: Path, *, published: bool) -> None:
    """Keep the original reservation when another caller already claimed it."""
    session = _store_session(journal_path)
    journal = WorkspaceWriteJournal(journal_path)
    snapshot = {'native_preparation': {'native_files': {'docs/decision.md': 'digest'}}}
    old = journal.begin(session, snapshot, source_revision=0, base=_BASE)
    assert old.operation_id is not None
    if published:
        journal.start_publication(session.session_id, old.operation_id)
    journal.cancel(session.session_id, old.operation_id, unstarted_only=True)

    journal = WorkspaceWriteJournal(journal_path)
    assert journal.is_pending(session.session_id) is published
    if not published:
        with pytest.raises(RevisionConflictError):
            journal.begin(session, snapshot, source_revision=0, base=None)
    bound = journal.begin(
        session, snapshot, source_revision=0, base=None if published else _BASE
    )
    assert (bound.operation_id == old.operation_id) is published
    assert bound.artifact_snapshot is not None
    assert json.loads(bound.artifact_snapshot) == snapshot


def test_journal_rejects_malformed_file_digests(journal_path: Path) -> None:
    """A reserved snapshot cannot supply an invalid native edit binding."""
    session = _store_session(journal_path)
    snapshot = {
        'native_preparation': {
            'native_files': {
                'docs/decision.md': {
                    'before_sha256': None,
                    'after_sha256': 'not a SHA-256 digest',
                },
            },
        },
    }
    intent = WorkspaceWriteJournal(journal_path).begin(
        session, snapshot, source_revision=0, base=_BASE
    )

    with pytest.raises(PersistenceConflictError):
        tuple(intent.native_files or ())


def test_journal_rejects_stale_source(journal_path: Path) -> None:
    """A stale workspace write can be retried only after the client reloads."""
    store = SessionStore(journal_path)
    session = make_session(make_property(), make_candidates())
    session.advance_revision()
    store.save(session)

    with pytest.raises(RevisionConflictError):
        WorkspaceWriteJournal(store.database).begin(
            session, {}, source_revision=0, base=_BASE
        )


def test_delayed_binding_cannot_claim_new_write(journal_path: Path) -> None:
    """A callback for a replaced operation must not attach its commit to the new one."""
    session = _store_session(journal_path)
    journal = WorkspaceWriteJournal(journal_path)
    first = journal.begin(session, {}, source_revision=0, base=_BASE)
    assert first.operation_id is not None
    journal.start_publication(session.session_id, first.operation_id)
    journal.cancel(session.session_id, first.operation_id)
    second = journal.begin(session, {}, source_revision=0, base=_BASE)
    assert second.operation_id is not None
    journal.start_publication(session.session_id, second.operation_id)

    with pytest.raises(PersistenceConflictError):
        journal.bind_commit(session.session_id, first.operation_id, 'old-commit')
    journal.bind_commit(session.session_id, second.operation_id, 'current-commit')
    assert (
        journal.begin(session, {}, source_revision=0, base=None).bound_commit
        == 'current-commit'
    )
