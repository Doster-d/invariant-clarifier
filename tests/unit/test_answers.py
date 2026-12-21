"""Verify clarification answer transitions."""

from typing import cast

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

from invariant_clarification.domain.enums import (
    CandidateStatus,
    ClarificationAnswer,
    Verdict,
)
from invariant_clarification.domain.errors import CandidateConflictError

CANDIDATE_ONE = 'C1'
CANDIDATE_TWO = 'C2'
CANDIDATE_THREE = 'C3'


@SVCs('invariant-clarification:SVC_CORE_0003')  # noqa: WPS226
def test_accept_excludes_contradiction() -> None:
    """Keep the candidate that accepts the chosen observation."""
    session = make_session(make_property(), make_candidates())
    question = question_for(session)

    session.apply_answer(question.question_id, ClarificationAnswer.ACCEPT)

    selected = next(
        evaluation.candidate_id
        for evaluation in question.evaluations
        if evaluation.verdict is Verdict.P
    )
    excluded = next(
        evaluation.candidate_id
        for evaluation in question.evaluations
        if evaluation.verdict is Verdict.F
    )
    statuses = {
        candidate.candidate_id: candidate.status for candidate in session.candidates
    }
    assert statuses[selected] is CandidateStatus.ACTIVE
    assert statuses[excluded] is CandidateStatus.EXCLUDED
    assert session.approvals == ()


@SVCs('invariant-clarification:SVC_CORE_0003')  # noqa: WPS226
def test_defer_keeps_question_open() -> None:
    """Preserve an unanswered question without semantic exclusion."""
    session = make_session(make_property(), make_candidates())
    question = question_for(session)

    session.apply_answer(question.question_id, ClarificationAnswer.DEFER)

    assert session.current_question == question
    assert all(
        candidate.status is CandidateStatus.ACTIVE for candidate in session.candidates
    )


@SVCs('invariant-clarification:SVC_CORE_0003')  # noqa: WPS226
def test_selection_keeps_one_open_question() -> None:
    """Do not create a second open question for one session."""
    session = make_session(make_property(), make_candidates())
    first = question_for(session)
    second = session.select_question((make_observations()[1],))

    assert second == first
    assert len(session.questions) == 1


@SVCs('invariant-clarification:SVC_CORE_0003')  # noqa: WPS226
def test_answer_requires_enum() -> None:
    """Require a typed clarification answer at the runtime boundary."""
    session = make_session(make_property(), make_candidates())
    question = question_for(session)

    with pytest.raises(TypeError, match='answer'):
        session.apply_answer(
            question.question_id,
            cast(ClarificationAnswer, 'defer'),
        )


@SVCs('invariant-clarification:SVC_CORE_0003')  # noqa: WPS226
def test_propose_adds_candidate() -> None:
    """Keep a proposed rule as a candidate until explicit approval."""
    session = make_session(make_property(), make_candidates())
    question = question_for(session)
    proposed = make_candidate(
        CANDIDATE_THREE,
        'Return a sorted set',
        'result == [1, 2, 3]',
    )

    session.apply_answer(
        question.question_id,
        ClarificationAnswer.PROPOSE,
        proposed_candidate=proposed,
    )

    assert {candidate.candidate_id for candidate in session.candidates} == {
        CANDIDATE_ONE,
        CANDIDATE_TWO,
        CANDIDATE_THREE,
    }
    assert session.approvals == ()
    restored = type(session).from_dict(session.to_dict())
    assert restored.decisions[-1].proposed_candidate_id == CANDIDATE_THREE


@SVCs('invariant-clarification:SVC_CORE_0003')  # noqa: WPS226
def test_reject_excludes_accepting_candidate() -> None:
    """Keep the candidate that rejects the chosen observation."""
    session = make_session(make_property(), make_candidates())
    question = question_for(session)

    session.apply_answer(question.question_id, ClarificationAnswer.REJECT)

    excluded = next(
        evaluation.candidate_id
        for evaluation in question.evaluations
        if evaluation.verdict is Verdict.P
    )
    selected = next(
        evaluation.candidate_id
        for evaluation in question.evaluations
        if evaluation.verdict is Verdict.F
    )
    statuses = {
        candidate.candidate_id: candidate.status for candidate in session.candidates
    }
    assert statuses[excluded] is CandidateStatus.EXCLUDED
    assert statuses[selected] is CandidateStatus.ACTIVE


@SVCs('invariant-clarification:SVC_CORE_0003')  # noqa: WPS226
def test_answer_reports_conflict() -> None:
    """Keep the question answerable after a conflicting response is rejected."""
    session = make_session(make_property(), make_candidates())
    question = question_for(session)
    snapshot = {
        **session.to_dict(),
        'questions': [
            {
                **question.to_dict(),
                'evaluations': [
                    {**evaluation.to_dict(), 'verdict': Verdict.F.value}
                    for evaluation in question.evaluations
                ],
            },
        ],
    }
    restored = type(session).from_dict(snapshot)

    with pytest.raises(CandidateConflictError, match='every candidate'):
        restored.apply_answer(question.question_id, ClarificationAnswer.ACCEPT)

    assert restored.to_dict() == snapshot
    decision = restored.apply_answer(question.question_id, ClarificationAnswer.REJECT)
    assert decision.excluded_candidate_ids == ()
    assert restored.active_candidates == session.candidates
    assert restored.current_question is None
