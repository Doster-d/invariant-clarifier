"""Continue saved sessions created before proposals replayed earlier answers."""

from dataclasses import replace
from pathlib import Path

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.integration.session_history_fixtures import (
    store_legacy_conflict,
    store_with_snapshot,
)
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
    Observation,
)
from invariant_clarification.persistence.sqlite import SessionStore

_DATABASE = 'legacy.sqlite3'
_PROPOSE = ClarificationAnswer.PROPOSE
_SELECTED = 'C2'


@SVCs(
    'invariant-clarification:SVC_CORE_0005',
    'invariant-clarification:SVC_CORE_APP_0003.1',
)
def test_continue_with_null_proposal_id(tmp_path: Path) -> None:
    """An omitted proposal and an explicit null both mean no proposal on ACCEPT."""
    session = make_session(make_property(), make_candidates())
    question = question_for(session)
    decision = session.apply_answer(question.question_id, ClarificationAnswer.ACCEPT)
    store = store_with_snapshot(
        tmp_path / _DATABASE,
        session,
        decisions=[{**decision.to_dict(), 'proposed_candidate_id': None}],
    )
    restored = store.load(session.session_id)
    restored.approve_rule(
        candidate_id=_SELECTED,
        scope=session.property_spec.scope,
        source='reviewer',
        basis='accepted example',
        question_id=question.question_id,
    )
    store.save(restored)
    assert store.load(session.session_id).approvals[0].candidate_id == _SELECTED
    assert store.load(session.session_id, revision=session.revision).decisions == (
        decision,
    )


@SVCs(
    'invariant-clarification:SVC_CORE_0005',
    'invariant-clarification:SVC_CORE_APP_0002.3',
)
def test_legacy_conflict_keeps_question(tmp_path: Path) -> None:
    """A new contradiction cannot close the last chance to supply a viable rule."""
    store = store_legacy_conflict(
        tmp_path / _DATABASE, project_id='demo', session_id='session-1'
    )
    restored = store.load('session-1')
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
    assert restored.decisions == store.load(restored.session_id).decisions
    restored.apply_answer(
        pending.question_id,
        _PROPOSE,
        proposed_candidate=make_candidate('D', 'Long input', 'size(input) == 4'),
    )
    store.save(restored)
    assert store.load(restored.session_id).active_candidates[0].candidate_id == 'D'


def _legacy_store_with_unsplit_batch(database: Path) -> SessionStore:
    other = make_candidate('other', 'Allow either outcome', 'true')
    session = make_session(make_property(), (*make_candidates(), other))
    session.apply_answer(question_for(session).question_id, ClarificationAnswer.ACCEPT)
    session.apply_answer(
        question_for(session).question_id,
        _PROPOSE,
        proposed_candidate=make_candidate('old', 'Long input', 'size(input) == 4'),
    )
    sample = {'input': [1, 2, 3, 4], 'result': [1, 3]}
    assert session.select_question((Observation(sample),)) is None
    candidates = [entry.to_dict() for entry in session.candidates]
    candidates[-1] = {
        **candidates[-1],
        'predicate_expression': 'input[2] == 3 && size(input) == 4',
    }
    return store_with_snapshot(
        database,
        session,
        candidates=candidates,
        decisions=[
            replace(entry, property_spec=None).to_dict() for entry in session.decisions
        ],
    )


@SVCs(
    'invariant-clarification:SVC_CORE_0005',
    'invariant-clarification:SVC_CORE_APP_0003.1',
)
def test_legacy_batch_survives_approval(tmp_path: Path) -> None:
    """Keep earlier reports even when approval persists a replay exclusion."""
    store = _legacy_store_with_unsplit_batch(tmp_path / _DATABASE)
    restored = store.load('session-1')
    assert tuple(entry.candidate_id for entry in restored.active_candidates) == (
        _SELECTED,
        'other',
    )
    approval = restored.approve_rule(
        candidate_id=_SELECTED,
        scope=restored.property_spec.scope,
        source='reviewer',
        basis='accepted example',
        question_id=restored.questions[0].question_id,
    )
    store.save(restored)

    approved = store.load(restored.session_id)
    assert approved.approvals == (approval,)
    assert approved.evaluated_observations == restored.evaluated_observations
