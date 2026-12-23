"""Recover the basis of an answer independently of any later rule approval."""

from dataclasses import replace
from pathlib import Path

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.unit.fixtures import (
    make_candidate,
    make_candidates,
    make_property,
    make_session,
    question_for,
)

from invariant_clarification.domain.enums import CandidateStatus, ClarificationAnswer
from invariant_clarification.persistence.sqlite import SessionStore
from invariant_clarification.session import ClarificationSession

_PROPOSAL = ClarificationAnswer.PROPOSE
_NEW_CANDIDATE = 'new'
_ANSWER = ClarificationAnswer.ACCEPT
_OWNER = 'owner'
_ORIGINAL = replace(make_property(), revision=7, scope='all integer lists')
_NARROWER_SCOPE = 'sorted lists'


def _approved_session() -> ClarificationSession:
    candidates = tuple(
        replace(candidate, property_revision=_ORIGINAL.revision)
        for candidate in make_candidates()
    )
    session = make_session(_ORIGINAL, candidates)
    question = question_for(session)
    session.apply_answer(question.question_id, ClarificationAnswer.DEFER)
    session.apply_answer(question.question_id, _ANSWER, source=_OWNER)
    session.approve_rule(
        candidate_id='C2',
        scope=_NARROWER_SCOPE,
        source=_OWNER,
        basis='only sorted lists were reviewed',
        question_id=question.question_id,
    )
    return session


def _reopen(database: Path, session: ClarificationSession) -> ClarificationSession:
    SessionStore(database).save(session)
    return SessionStore(database).load(session.session_id)


@SVCs('invariant-clarification:SVC_CORE_0005')
def test_only_final_save_keeps_original_scope(tmp_path: Path) -> None:
    """The first persisted snapshot may already have a different approved scope."""
    restored = _reopen(tmp_path / 'history.sqlite3', _approved_session())
    deferred, accepted = restored.decisions
    assert deferred.property_spec == accepted.property_spec == _ORIGINAL
    assert (accepted.question_id, accepted.source) == (
        restored.questions[0].question_id,
        _OWNER,
    )
    assert restored.property_spec.scope == _NARROWER_SCOPE
    assert restored.property_spec.revision == _ORIGINAL.revision + 1
    assert restored.candidates[1].property_revision == _ORIGINAL.revision


@pytest.mark.parametrize('field', ['scope', 'property_id', 'revision'])
def test_refuse_decision_from_another_context(field: str) -> None:
    """Do not let a snapshot reassign a prior answer to the current property."""
    session = make_session(make_property(), make_candidates())
    decision = session.apply_answer(question_for(session).question_id, _ANSWER)
    wrong = {
        **session.property_spec.to_dict(),
        field: 2 if field == 'revision' else 'x',
    }
    snapshot = {
        **session.to_dict(),
        'decisions': [{**decision.to_dict(), 'property_spec': wrong}],
    }
    with pytest.raises(ValueError, match='decision property'):
        ClarificationSession.from_dict(snapshot)


@SVCs(
    'invariant-clarification:SVC_CORE_0005',
    'invariant-clarification:SVC_CORE_APP_0002.3',
)
@pytest.mark.parametrize(
    ('answer', 'alternative_rule', 'contradiction'),
    [
        (_ANSWER, 'true', 'result == [1, 2, 3]'),
        (ClarificationAnswer.REJECT, 'result == []', 'result == [1, 3]'),
    ],
)
def test_proposal_respects_saved_answers(
    tmp_path: Path,
    answer: ClarificationAnswer,
    alternative_rule: str,
    contradiction: str,
) -> None:
    """A new interpretation cannot undo a definite answer after a restart."""
    session = make_session(
        make_property(),
        (
            *make_candidates(),
            make_candidate('other', 'Another policy', alternative_rule),
        ),
    )
    first = question_for(session)
    session.apply_answer(first.question_id, answer)
    database = tmp_path / 'earlier.sqlite3'
    session = _reopen(database, session)
    later = question_for(session)
    assert later.observation != first.observation
    decision = session.apply_answer(
        later.question_id,
        _PROPOSAL,
        proposed_candidate=make_candidate(
            _NEW_CANDIDATE, 'Reconsider the earlier output', contradiction
        ),
    )
    assert (decision.excluded_candidate_ids, decision.conflicting_question_id) == (
        (_NEW_CANDIDATE,),
        first.question_id,
    )
    _check_exclusion(_reopen(database, session))


def _check_exclusion(restored: ClarificationSession) -> None:
    first, later = restored.questions
    decision = restored.decisions[-1]
    assert decision.excluded_candidate_ids == ('new',)
    assert restored.candidates[-1].status is CandidateStatus.EXCLUDED
    assert decision.conflicting_question_id == first.question_id
    assert restored.select_question((first.observation,)) is None
    with pytest.raises(ValueError, match='active candidate'):
        restored.approve_rule(
            candidate_id='new',
            scope=restored.property_spec.scope,
            source=_OWNER,
            basis='new suggestion',
            question_id=later.question_id,
        )


def test_legacy_answer_does_not_invent_provenance() -> None:
    """Loading an older session must not rewrite its evidence on the next save."""
    session = make_session(make_property(), make_candidates())
    decision = session.apply_answer(question_for(session).question_id, _ANSWER)
    snapshot = {
        **session.to_dict(),
        'decisions': [replace(decision, property_spec=None).to_dict()],
        'candidates': [
            replace(candidate, property_id=None).to_dict()
            for candidate in session.candidates
        ],
    }
    restored = ClarificationSession.from_dict(snapshot)
    assert restored.decisions[0].property_spec is None
    assert restored.to_dict() == snapshot
