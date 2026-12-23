"""Verify clarification answer transitions."""

from dataclasses import replace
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
from invariant_clarification.domain.observation import Observation
from invariant_clarification.session import ClarificationSession

CANDIDATE_ONE = 'C1'
CANDIDATE_TWO = 'C2'
CANDIDATE_THREE = 'C3'
_SOURCE = 'reviewer'
_BASIS = 'reviewed the observed output'


@pytest.mark.parametrize(
    ('answer', 'survivor', 'opposed'),
    [
        (ClarificationAnswer.ACCEPT, Verdict.P, Verdict.F),
        (ClarificationAnswer.REJECT, Verdict.F, Verdict.P),
    ],
)
@SVCs(
    'invariant-clarification:SVC_CORE_0003',  # noqa: WPS226
    'invariant-clarification:SVC_CORE_APP_0002.3',  # noqa: WPS226
)
def test_definite_answer_excludes_contradiction(
    answer: ClarificationAnswer, survivor: Verdict, opposed: Verdict
) -> None:
    """Keep the candidate that agrees with the definite answer."""
    session = make_session(make_property(), make_candidates())
    question = question_for(session)

    session.apply_answer(question.question_id, answer, source=_SOURCE, basis=_BASIS)

    selected = next(
        evaluation.candidate_id
        for evaluation in question.evaluations
        if evaluation.verdict is survivor
    )
    excluded = next(
        evaluation.candidate_id
        for evaluation in question.evaluations
        if evaluation.verdict is opposed
    )
    assert {
        candidate.candidate_id: candidate.status for candidate in session.candidates
    } == {
        selected: CandidateStatus.ACTIVE,
        excluded: CandidateStatus.EXCLUDED,
    }
    assert session.current_question is None
    decision = session.decisions[-1]
    assert (decision.answer, decision.source, decision.basis) == (
        answer,
        _SOURCE,
        _BASIS,
    )
    assert session.approvals == ()


@SVCs(
    'invariant-clarification:SVC_CORE_0003',  # noqa: WPS226
    'invariant-clarification:SVC_CORE_APP_0002.3',  # noqa: WPS226
)
def test_defer_keeps_question_open() -> None:
    """Preserve an unanswered question without semantic exclusion."""
    session = make_session(make_property(), make_candidates())
    question = question_for(session)

    session.apply_answer(
        question.question_id, ClarificationAnswer.DEFER, source=_SOURCE, basis=_BASIS
    )

    assert session.current_question == question
    assert all(
        candidate.status is CandidateStatus.ACTIVE for candidate in session.candidates
    )
    decision = session.decisions[-1]
    assert (decision.answer, decision.source, decision.basis) == (
        ClarificationAnswer.DEFER,
        _SOURCE,
        _BASIS,
    )


@SVCs('invariant-clarification:SVC_CORE_0002')
def test_selection_keeps_one_open_question() -> None:
    """Do not create a second open question for one session."""
    session = make_session(make_property(), make_candidates())
    first = question_for(session)
    second = session.select_question((make_observations()[1],))

    assert second == first
    assert len(session.questions) == 1


def test_answer_requires_enum() -> None:
    """Require a typed clarification answer at the runtime boundary."""
    session = make_session(make_property(), make_candidates())
    question = question_for(session)

    with pytest.raises(TypeError, match='answer'):
        session.apply_answer(
            question.question_id,
            cast(ClarificationAnswer, 'defer'),
        )


@SVCs(
    'invariant-clarification:SVC_CORE_0005',
    'invariant-clarification:SVC_CORE_APP_0002.3',  # noqa: WPS226
)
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
        source=_SOURCE,
        basis=_BASIS,
        proposed_candidate=proposed,
    )

    assert {candidate.candidate_id for candidate in session.active_candidates} == {
        CANDIDATE_ONE,
        CANDIDATE_TWO,
        CANDIDATE_THREE,
    }
    assert session.current_question is None
    assert session.approvals == ()
    restored = type(session).from_dict(session.to_dict())
    decision = restored.decisions[-1]
    assert (
        decision.answer,
        decision.proposed_candidate_id,
        decision.source,
        decision.basis,
    ) == (
        ClarificationAnswer.PROPOSE,
        CANDIDATE_THREE,
        _SOURCE,
        _BASIS,
    )


def _restored_legacy_proposal() -> ClarificationSession:
    session = make_session(
        make_property(),
        (*make_candidates(), make_candidate('other', 'Allow either outcome', 'true')),
    )
    session.apply_answer(question_for(session).question_id, ClarificationAnswer.ACCEPT)
    session.apply_answer(
        question_for(session).question_id,
        ClarificationAnswer.PROPOSE,
        proposed_candidate=make_candidate(
            CANDIDATE_THREE, 'Long input', 'size(input) == 4'
        ),
    )
    sample = {'input': [1, 3, 3], 'result': [1, 3]}
    assert session.select_question((Observation(sample),)) is not None
    snapshot = dict(session.to_dict())
    # Older snapshots admitted a proposal that contradicted the first answer.
    # Its historical report for the latest question is unchanged (F).
    candidates = [entry.to_dict() for entry in session.candidates]
    candidates[-1] = {**candidates[-1], 'predicate_expression': 'false'}
    snapshot['candidates'] = candidates
    snapshot['decisions'] = [
        replace(entry, property_spec=None).to_dict() for entry in session.decisions
    ]
    return ClarificationSession.from_dict(snapshot)


@SVCs(
    'invariant-clarification:SVC_CORE_0003',  # noqa: WPS226
    'invariant-clarification:SVC_CORE_APP_0002.3',  # noqa: WPS226
)
def test_answer_reports_conflict() -> None:
    """Keep the question answerable after a conflicting response is rejected."""
    restored = _restored_legacy_proposal()
    question = restored.current_question
    assert question is not None
    before = restored.to_dict()

    with pytest.raises(CandidateConflictError, match='every candidate'):
        restored.apply_answer(question.question_id, ClarificationAnswer.REJECT)

    assert restored.to_dict() == before
    decision = restored.apply_answer(question.question_id, ClarificationAnswer.ACCEPT)
    assert decision.excluded_candidate_ids == (CANDIDATE_THREE,)
    assert tuple(entry.candidate_id for entry in restored.active_candidates) == (
        CANDIDATE_TWO,
        'other',
    )
    assert restored.current_question is None
