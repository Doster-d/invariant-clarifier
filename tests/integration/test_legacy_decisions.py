"""Continue saved sessions created before proposals replayed earlier answers."""

import json
import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest
from tests.unit.fixtures import (
    make_candidate,
    make_candidates,
    make_property,
    make_session,
    question_for,
)

from invariant_clarification import (
    CandidateConflictError,
    ClarificationAnswer,
    ClarificationSession,
    Observation,
)
from invariant_clarification.persistence.sqlite import SessionStore

_DATABASE = 'legacy.sqlite3'
_PROPOSE = ClarificationAnswer.PROPOSE


def _legacy_store(
    tmp_path: Path, session: ClarificationSession, **fields: object
) -> SessionStore:
    database = tmp_path / _DATABASE
    SessionStore(database).save(session)
    old_snapshot = json.dumps({**session.to_dict(), **fields}, sort_keys=True)
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute(
            'UPDATE session_revisions SET snapshot = ? '
            'WHERE session_id = ? AND revision = ?',
            (old_snapshot, session.session_id, session.revision),
        )
    return SessionStore(database)


def test_continue_with_null_proposal_id(tmp_path: Path) -> None:
    """An omitted proposal and an explicit null both mean no proposal on ACCEPT."""
    session = make_session(make_property(), make_candidates())
    question = question_for(session)
    decision = session.apply_answer(question.question_id, ClarificationAnswer.ACCEPT)
    store = _legacy_store(
        tmp_path,
        session,
        decisions=[{**decision.to_dict(), 'proposed_candidate_id': None}],
    )
    restored = store.load(session.session_id)
    restored.approve_rule(
        candidate_id='C2',
        scope=session.property_spec.scope,
        source='reviewer',
        basis='accepted example',
        question_id=question.question_id,
    )
    store.save(restored)
    assert store.load(session.session_id).approvals[0].candidate_id == 'C2'
    assert store.load(session.session_id, revision=session.revision).decisions == (
        decision,
    )


def _ask(session: ClarificationSession, numbers: list[int], output: list[int]) -> str:
    example = Observation.from_value({'input': numbers, 'result': output})
    question = session.select_question((example,))
    assert question is not None
    return question.question_id


def _pending_proposals() -> ClarificationSession:
    other = make_candidate('other', 'Allow either list', 'true')
    session = make_session(make_property(), (*make_candidates(), other))
    session.apply_answer(question_for(session).question_id, ClarificationAnswer.ACCEPT)
    session.apply_answer(
        question_for(session).question_id,
        _PROPOSE,
        proposed_candidate=make_candidate('A', 'Long input', 'size(input) == 4'),
    )
    session.apply_answer(
        _ask(session, [1, 2, 3], [1, 2, 3]),
        _PROPOSE,
        proposed_candidate=make_candidate(
            'B', 'Long input and short output', 'size(input) == 4 && size(result) == 2'
        ),
    )
    # Reject both original survivors. Only A and B disagree on the last example.
    question_id = _ask(session, [1, 3, 3], [1, 3])
    session.apply_answer(question_id, ClarificationAnswer.REJECT)
    session.apply_answer(
        _ask(session, [1, 2, 3, 3], [1, 2, 3]), ClarificationAnswer.DEFER
    )
    return session


def _legacy_candidates(session: ClarificationSession):
    # Older versions admitted both proposals even though neither accepted
    # the first input. Their verdicts on all subsequent inputs are unchanged.
    for candidate in session.candidates:
        if candidate.candidate_id in {'A', 'B'}:
            predicate = f'input[2] == 3 && ({candidate.predicate_expression})'
            yield replace(candidate, predicate_expression=predicate).to_dict()
        else:
            yield candidate.to_dict()


def test_legacy_conflict_keeps_question(tmp_path: Path) -> None:
    """A new contradiction cannot close the last chance to supply a viable rule."""
    session = _pending_proposals()
    store = _legacy_store(
        tmp_path,
        session,
        candidates=list(_legacy_candidates(session)),
        decisions=[
            replace(entry, property_spec=None).to_dict() for entry in session.decisions
        ],
    )
    restored = store.load(session.session_id)
    pending = restored.current_question
    assert pending is not None
    assert not restored.active_candidates
    with pytest.raises(CandidateConflictError, match='active candidate'):
        restored.apply_answer(
            pending.question_id,
            _PROPOSE,
            proposed_candidate=make_candidate('C', 'Never accept', 'false'),
        )
    assert restored.current_question == pending
    assert restored.decisions == store.load(session.session_id).decisions
    restored.apply_answer(
        pending.question_id,
        _PROPOSE,
        proposed_candidate=make_candidate('D', 'Long input', 'size(input) == 4'),
    )
    store.save(restored)
    assert store.load(session.session_id).active_candidates[0].candidate_id == 'D'
