"""Verify append-only SQLite persistence for clarification sessions."""

# flake8: noqa: WPS118, WPS204, WPS226
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.unit.fixtures import (
    make_candidates,
    make_observations,
    make_property,
    make_session,
)

from invariant_clarification.domain.enums import CandidateStatus, ClarificationAnswer
from invariant_clarification.domain.errors import PersistenceConflictError
from invariant_clarification.persistence.sqlite import SessionStore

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
def test_store_saves_session_and_artifacts_atomically(tmp_path: Path) -> None:
    """Persist both snapshots with the same revision metadata."""
    database = tmp_path / database_name
    session = make_session(make_property(), make_candidates())
    store = SessionStore(database)

    store.save_snapshot(
        session,
        {'verification_set': {'requirement_id': 'CORE_APP_0001'}},
    )

    artifacts = store.load_artifacts(session_name)
    assert artifacts['revision'] == session.revision
    assert store.revisions(session_name) == (session.revision,)


@SVCs('invariant-clarification:SVC_CORE_0005')
def test_store_rolls_back_both_snapshots_on_conflict(tmp_path: Path) -> None:
    """Do not leave a session row when its artifact row conflicts."""
    database = tmp_path / database_name
    store = SessionStore(database)
    session = make_session(make_property(), make_candidates())
    store.save_snapshot(session, {'verification_set': {'revision': 0}})
    conflicting = make_session(
        replace(make_property(), description='changed description'),
        make_candidates(),
    )

    with pytest.raises(PersistenceConflictError):
        store.save_snapshot(conflicting, {'verification_set': {'revision': 1}})

    assert (
        store.load(session_name).property_spec.description == 'Remove repeated values'
    )
    artifacts = store.load_artifacts(session_name)
    verification_set = cast(dict[str, object], artifacts['verification_set'])
    assert verification_set['revision'] == 0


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
