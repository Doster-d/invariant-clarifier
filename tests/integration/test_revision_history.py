"""Exercise exact session revision reads against persisted SQLite history."""

import json
import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.unit.fixtures import (
    make_candidates,
    make_property,
    make_session,
    question_for,
)

from invariant_clarification import ClarificationAnswer, ClarificationSession
from invariant_clarification.domain.errors import (
    PersistenceConflictError,
    StoredStateError,
)
from invariant_clarification.persistence.sqlite import SessionStore

_SESSION_ID = 'session-1'
_DATABASE_NAME = 'state.sqlite3'
_INITIAL_SCOPE = 'one list operation'
_APPROVED_SCOPE = 'lists with stable order'
_UNSTORABLE_REVISION = 0x8000000000000000


@pytest.fixture
def history(tmp_path: Path) -> SessionStore:
    """Reopen a store after saving each stage of the clarification."""
    database = tmp_path / _DATABASE_NAME
    store = SessionStore(database)
    session = make_session(make_property(), make_candidates())
    store.save(session)
    question = question_for(session)
    store.save(session)
    session.apply_answer(question.question_id, ClarificationAnswer.ACCEPT)
    store.save(session)
    session.approve_rule(
        candidate_id='C2',
        scope=_APPROVED_SCOPE,
        source='reviewer',
        basis='approved for this scope',
        question_id=question.question_id,
    )
    store.save(session)
    return SessionStore(database)


@SVCs(
    'invariant-clarification:SVC_CORE_0005',
    'invariant-clarification:SVC_CORE_APP_0003.1',
)
def test_read_each_saved_stage(history: SessionStore) -> None:
    """Approval must not rewrite earlier question, decision, or scope state."""
    initial = history.load(_SESSION_ID, revision=0)
    before_answer = history.load(_SESSION_ID, revision=1)
    answered = history.load(_SESSION_ID, revision=2)
    approved = history.load(_SESSION_ID, revision=3)

    assert before_answer.current_question is not None
    assert (
        history.revisions(_SESSION_ID),
        initial.revision,
        initial.current_question,
        before_answer.decisions,
        history.load(_SESSION_ID).property_spec,
        history.load(_SESSION_ID, revision=None).property_spec,
    ) == ((0, 1, 2, 3), 0, None, (), approved.property_spec, approved.property_spec)
    assert (
        answered.decisions[0].answer,
        answered.decisions[0].question_id,
        answered.property_spec.scope,
        tuple(entry.candidate_id for entry in answered.active_candidates),
    ) == (
        ClarificationAnswer.ACCEPT,
        before_answer.current_question.question_id,
        _INITIAL_SCOPE,
        ('C2',),
    )
    assert (
        approved.decisions,
        approved.questions,
        approved.source_references,
    ) == (answered.decisions, answered.questions, ('user', 'reviewer'))
    assert (
        approved.approvals[0].candidate_id,
        approved.approvals[0].property_revision,
        approved.property_spec.revision,
        approved.property_spec.scope,
    ) == (
        'C2',
        answered.property_spec.revision + 1,
        answered.property_spec.revision + 1,
        _APPROVED_SCOPE,
    )


@pytest.mark.parametrize('revision', [0, 3], ids=['historical', 'latest'])
@SVCs('invariant-clarification:SVC_CORE_APP_0003.1')
def test_conflicting_save_keeps_old_revision(
    history: SessionStore, revision: int
) -> None:
    """A competing snapshot cannot replace a historical or latest row."""
    original = history.load(_SESSION_ID, revision=revision).to_dict()
    conflicting = make_session(
        replace(make_property(), description='different property'),
        make_candidates(),
    )
    for _ in range(revision):
        conflicting.advance_revision()

    with pytest.raises(PersistenceConflictError, match='conflicting'):
        history.save(conflicting)

    assert history.load(_SESSION_ID, revision=revision).to_dict() == original


@pytest.mark.parametrize(
    ('session_id', 'revision'),
    [(_SESSION_ID, 1), ('missing-session', 0), (_SESSION_ID, _UNSTORABLE_REVISION)],
    ids=['gap-in-session', 'unknown-session', 'beyond-sqlite-integer'],
)
def test_missing_revision_does_not_fall_back(
    tmp_path: Path,
    session_id: str,
    revision: int,
) -> None:
    """Do not substitute another revision or a version of another session."""
    store = SessionStore(tmp_path / _DATABASE_NAME)
    session = make_session(make_property(), make_candidates())
    store.save(session)
    session.advance_revision()
    session.advance_revision()
    store.save(session)
    other = ClarificationSession(
        project_id=session.project_id,
        session_id='other-session',
        property_spec=make_property(),
        candidates=make_candidates(),
    )
    other.advance_revision()
    store.save(other)

    with pytest.raises(KeyError):
        store.load(session_id, revision=revision)


@pytest.mark.parametrize('revision', [False, True, float(0), '0', -1])
def test_read_rejects_invalid_revision(history: SessionStore, revision: object) -> None:
    """Reject non-integers and negative integers rather than coercing them."""
    with pytest.raises(TypeError, match='non-negative revision integer'):
        history.load(_SESSION_ID, revision=cast(int, revision))


def test_read_reports_corrupt_historical_revision(
    tmp_path: Path,
    history: SessionStore,
) -> None:
    """A valid snapshot body with the wrong row identity is still corrupt."""
    database = tmp_path / _DATABASE_NAME
    latest = history.load(_SESSION_ID)
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute(
            'UPDATE session_revisions SET snapshot = ? '
            'WHERE session_id = ? AND revision = ?',
            (json.dumps(latest.to_dict()), _SESSION_ID, 0),
        )

    with pytest.raises(StoredStateError, match='invalid stored session snapshot'):
        history.load(_SESSION_ID, revision=0)
    assert history.load(_SESSION_ID).revision == latest.revision
