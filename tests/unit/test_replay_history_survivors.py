"""Preserve proposal provenance and single-candidate session history."""

from dataclasses import replace

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.unit.fixtures import (
    make_candidate,
    make_candidates,
    make_observations,
    make_property,
    make_session,
    question_for,
)

from invariant_clarification.domain.enums import ClarificationAnswer
from invariant_clarification.session import ClarificationSession

_CONFLICTING = 'conflicting'
_PROPOSE = ClarificationAnswer.PROPOSE


def _proposal_history() -> ClarificationSession:
    session = make_session(make_property(), make_candidates())
    session.apply_answer(
        question_for(session).question_id,
        _PROPOSE,
        proposed_candidate=make_candidate('either', 'Allow either list', 'true'),
    )
    _, observation = make_observations()
    definite = session.select_question((observation,))
    assert definite is not None
    session.apply_answer(definite.question_id, ClarificationAnswer.ACCEPT)
    session.apply_answer(
        question_for(session).question_id,
        _PROPOSE,
        proposed_candidate=make_candidate(_CONFLICTING, 'Reject both lists', 'false'),
    )
    return session


@SVCs(
    'invariant-clarification:SVC_CORE_0005',
    'invariant-clarification:SVC_CORE_APP_0002.3',
)
def test_proposal_replays_later_definite_answer() -> None:
    """An earlier proposal does not hide a later definite answer from replay."""
    session = _proposal_history()
    restored = ClarificationSession.from_dict(session.to_dict())

    conflict = restored.decisions[-1]
    assert conflict.conflicting_question_id == session.questions[1].question_id
    assert conflict.excluded_candidate_ids == (_CONFLICTING,)


@SVCs('invariant-clarification:SVC_CORE_0005')
def test_proposal_is_not_a_conflict_source() -> None:
    """Only a definite answer can justify a recorded proposal exclusion."""
    session = _proposal_history()
    first, definite, conflict = session.decisions
    conflict = replace(conflict, conflicting_question_id=first.question_id)
    snapshot = {
        **session.to_dict(),
        'decisions': [first.to_dict(), definite.to_dict(), conflict.to_dict()],
    }

    with pytest.raises(ValueError, match='earlier definite answer'):
        ClarificationSession.from_dict(snapshot)


@SVCs('invariant-clarification:SVC_CORE_0005')
def test_restore_single_candidate_history() -> None:
    """A session need not have competing candidates to retain its evaluations."""
    candidates = make_candidates()[:1]
    session = make_session(make_property(), candidates)
    assert session.select_question(make_observations()) is None

    restored = ClarificationSession.from_dict(session.to_dict())

    assert restored.active_candidates == candidates
    assert restored.evaluated_observations == session.evaluated_observations
