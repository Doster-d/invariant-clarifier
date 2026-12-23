"""Reject snapshots that could apply a real answer to the wrong candidate."""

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

from invariant_clarification import (
    ClarificationAnswer,
    ClarificationSession,
    select_distinguishing_question,
)


def test_duplicate_identity_is_not_a_split() -> None:
    """The caller must be able to identify exactly one candidate to exclude."""
    first, second = make_candidates()
    duplicate = replace(second, candidate_id=first.candidate_id)
    with pytest.raises(ValueError, match='unique candidate'):
        select_distinguishing_question((first, duplicate), make_observations())


@SVCs('invariant-clarification:SVC_CORE_0005')  # noqa: WPS226
def test_restore_rejects_reactivation() -> None:
    """The saved answer outweighs an inconsistent active flag."""
    session = make_session(make_property(), make_candidates())
    previous = [entry.to_dict() for entry in session.candidates]
    session.apply_answer(question_for(session).question_id, ClarificationAnswer.ACCEPT)
    with pytest.raises(ValueError, match='excluded candidate'):
        ClarificationSession.from_dict({**session.to_dict(), 'candidates': previous})


@pytest.mark.parametrize('candidate_id', ['unknown', 'C2'])
@SVCs('invariant-clarification:SVC_CORE_0005')
def test_question_rejects_wrong_ids(candidate_id: str) -> None:
    """An unknown or repeated ID cannot hide the F verdict from a new answer."""
    session = make_session(make_property(), make_candidates())
    question = question_for(session)
    first, second = question.evaluations
    changed = replace(
        question,
        evaluations=(replace(first, candidate_id=candidate_id), second),
    )
    with pytest.raises(ValueError, match='question evaluations'):
        ClarificationSession.from_dict(
            {**session.to_dict(), 'questions': [changed.to_dict()]}
        )


@SVCs('invariant-clarification:SVC_CORE_0005')
def test_foreign_question_cannot_become_current() -> None:
    """A session name change must not authorize answering the original question."""
    session = make_session(make_property(), make_candidates())
    question_for(session)
    with pytest.raises(ValueError, match='question ID'):
        ClarificationSession.from_dict({**session.to_dict(), 'session_id': 'other'})


@SVCs('invariant-clarification:SVC_CORE_0005')
def test_reject_second_definite_answer() -> None:
    """Replay must not prefer the last of two incompatible answers."""
    session = make_session(make_property(), make_candidates())
    original = session.apply_answer(
        question_for(session).question_id, ClarificationAnswer.ACCEPT
    )
    opposite = replace(original, answer=ClarificationAnswer.REJECT)
    with pytest.raises(ValueError, match='decision order'):
        ClarificationSession.from_dict(
            {**session.to_dict(), 'decisions': [original.to_dict(), opposite.to_dict()]}
        )


@SVCs('invariant-clarification:SVC_CORE_0005')
def test_unrelated_deferral_cannot_enter_history() -> None:
    """A deferral also needs the actual question to which the user responded."""
    session = make_session(make_property(), make_candidates())
    answer = session.apply_answer(
        question_for(session).question_id, ClarificationAnswer.DEFER
    )
    unrelated = replace(answer, question_id='elsewhere')
    with pytest.raises(ValueError, match='decision order'):
        ClarificationSession.from_dict(
            {**session.to_dict(), 'decisions': [unrelated.to_dict()]}
        )


@SVCs('invariant-clarification:SVC_CORE_0005')
def test_open_question_cannot_skip_a_rule() -> None:
    """Reject a question that cannot account for one of the eligible rules."""
    third = make_candidate('C3', 'Allow either outcome', 'true')
    session = make_session(make_property(), (*make_candidates(), third))
    question = question_for(session)
    partial = replace(question, evaluations=question.evaluations[:2])
    snapshot = dict(session.to_dict())
    snapshot.pop('evaluated_observations')
    snapshot['questions'] = [partial.to_dict()]
    with pytest.raises(ValueError, match='question evaluations'):
        ClarificationSession.from_dict(snapshot)
