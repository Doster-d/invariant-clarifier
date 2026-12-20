"""Verify append-only SQLite persistence for clarification sessions."""

# flake8: noqa: WPS118, WPS204, WPS226
import json
import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from sqlalchemy.exc import IntegrityError
from tests.unit.fixtures import (
    make_candidates,
    make_observations,
    make_property,
    make_session,
)

from invariant_clarification.domain.enums import CandidateStatus, ClarificationAnswer
from invariant_clarification.domain.errors import PersistenceConflictError
from invariant_clarification.persistence.sqlite import (
    SessionStore,
    WorkspaceWriteJournal,
)

session_name = 'session-1'
database_name = 'state.sqlite3'


@SVCs('invariant-clarification:SVC_CORE_0005')  # noqa: WPS226
def test_store_restores_latest(tmp_path: Path) -> None:  # noqa: WPS210, WPS218
    """Restore questions and decisions after the store object is recreated."""
    database = tmp_path / database_name
    session = make_session(make_property(), make_candidates())
    store = SessionStore(database)
    store.save(session)

    question = session.select_question((make_observations()[0],))
    assert question is not None
    store.save(session)
    assert SessionStore(database).load(session_name).current_question == question
    session.apply_answer(
        question.question_id,
        ClarificationAnswer.ACCEPT,
        source='answer-source',
        basis='accepted observation',
    )
    selected = next(
        candidate.candidate_id
        for candidate in session.candidates
        if candidate.status is CandidateStatus.ACTIVE
    )
    session.approve_rule(
        candidate_id=selected,
        scope='lists with stable order',
        source='approval-source',
        basis='accepted rule',
        question_id=question.question_id,
    )
    store.save(session)

    restored = SessionStore(database).load(session_name)
    assert restored.project_id == 'demo'
    assert restored.revision == session.revision
    assert restored.evaluated_observations == session.evaluated_observations
    assert restored.decisions == session.decisions
    assert restored.candidates == session.candidates
    assert restored.current_question is None
    assert restored.property_spec == session.property_spec
    assert restored.approvals == session.approvals
    assert restored.source_references == (
        'answer-source',
        'approval-source',
    )


@SVCs('invariant-clarification:SVC_CORE_0005')
def test_failed_artifact_write_preserves_previous_snapshot(tmp_path: Path) -> None:
    """A failed artifact insert must not advance the reopened session."""
    database = tmp_path / database_name
    session = make_session(make_property(), make_candidates())
    store = SessionStore(database)
    store.save_snapshot(session, {'verification_set': {'requirement_id': 'approved'}})
    previous_revision = session.revision
    session.select_question((make_observations()[0],))
    with sqlite3.connect(database) as connection:
        connection.execute(
            'CREATE TRIGGER reject_artifact '
            'BEFORE INSERT ON project_artifact_revisions '
            "BEGIN SELECT RAISE(ABORT, 'artifact disk write failed'); END",
        )

    with pytest.raises(IntegrityError, match='artifact disk write failed'):
        store.save_snapshot(session, {'verification_set': {'requirement_id': 'new'}})

    reopened = SessionStore(database)
    restored = reopened.load(session_name)
    assert restored.revision == previous_revision
    assert restored.current_question is None
    assert reopened.load_artifacts(session_name)['verification_set'] == {
        'requirement_id': 'approved',
    }


@SVCs('invariant-clarification:SVC_CORE_0005')
def test_store_is_append_only(tmp_path: Path) -> None:
    """Keep one row for each session revision when saving twice."""
    database = tmp_path / database_name
    session = make_session(make_property(), make_candidates())
    store = SessionStore(database)

    store.save(session)
    store.save(session)

    assert store.revisions(session_name) == (0,)


@SVCs('invariant-clarification:SVC_CORE_0005')
def test_store_rejects_conflicting_same_revision(tmp_path: Path) -> None:
    """Reject a different snapshot that reuses a stored revision."""
    database = tmp_path / database_name
    store = SessionStore(database)
    store.save(make_session(make_property(), make_candidates()))
    conflicting = make_session(
        replace(make_property(), description='different property'),
        make_candidates(),
    )

    with pytest.raises(PersistenceConflictError, match='conflicting'):
        store.save(conflicting)


@SVCs('invariant-clarification:SVC_CORE_0005')
def test_store_keeps_prior_decisions(tmp_path: Path) -> None:
    """Keep accepted decisions available after the session advances."""
    database = tmp_path / database_name
    session = make_session(make_property(), make_candidates())
    store = SessionStore(database)
    question = session.select_question((make_observations()[0],))
    assert question is not None
    session.apply_answer(question.question_id, ClarificationAnswer.ACCEPT)
    store.save(session)

    session.select_question((make_observations()[0],))
    store.save(session)
    restored = store.load(session_name)

    assert len(restored.decisions) == 1
    assert restored.decisions[0].answer is ClarificationAnswer.ACCEPT


@pytest.mark.parametrize('published', [False, True])
def test_only_release_unstarted_intent(tmp_path: Path, *, published: bool) -> None:
    """Keep the original reservation when another caller already claimed it."""
    database = tmp_path / database_name
    session = make_session(make_property(), make_candidates())
    SessionStore(database).save(session)
    journal = WorkspaceWriteJournal(database)
    snapshot = {'native_preparation': {'native_files': {'docs/decision.md': 'digest'}}}
    old = journal.begin(session, snapshot, source_revision=0, base=(0, 'base'))
    assert old.operation_id is not None
    if published:
        journal.start_publication(session.session_id, old.operation_id)
    journal.cancel(session.session_id, old.operation_id, unstarted_only=True)

    restarted = WorkspaceWriteJournal(database)
    assert restarted.is_pending(session.session_id) is published
    bound = restarted.begin(session, snapshot, source_revision=0, base=(0, 'base'))
    assert (bound.operation_id == old.operation_id) is published
    assert bound.artifact_snapshot is not None
    assert json.loads(bound.artifact_snapshot) == snapshot
