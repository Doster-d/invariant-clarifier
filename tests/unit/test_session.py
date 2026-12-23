"""Verify isolation of in-memory session transitions."""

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

from invariant_clarification.domain.enums import CandidateStatus, ClarificationAnswer
from invariant_clarification.session import ClarificationSession, new_session_id


def test_draft_keeps_original_question_open() -> None:
    """Closing a question in a draft cannot change the committed session."""
    session = make_session(make_property(), make_candidates())
    question = question_for(session)
    before = session.to_dict()

    draft = session.draft()

    draft.apply_answer(question.question_id, ClarificationAnswer.ACCEPT)

    assert draft.current_question is None
    assert session.to_dict() == before


def test_artifact_transition_only_bumps_revision() -> None:
    """Keep the clarification history on a revision for external artifacts."""
    session = make_session(make_property(), make_candidates())
    question = question_for(session)
    session.apply_answer(question.question_id, ClarificationAnswer.ACCEPT)
    expected = {**session.to_dict(), 'revision': session.revision + 1}

    session.advance_revision()

    assert session.to_dict() == expected


@SVCs('invariant-clarification:SVC_CORE_0005')
def test_restore_rejects_dangling_proposed_id() -> None:
    """Reject explicit proposal provenance that points outside the candidate set."""
    session = make_session(make_property(), make_candidates())
    question = question_for(session)
    session.apply_answer(
        question.question_id,
        ClarificationAnswer.PROPOSE,
        proposed_candidate=make_candidate('C3', 'Keep distinct values', 'true'),
    )
    snapshot = {
        **session.to_dict(),
        'candidates': [candidate.to_dict() for candidate in session.candidates[:-1]],
    }

    with pytest.raises(ValueError, match='proposed candidate ID not found'):
        type(session).from_dict(snapshot)


@pytest.mark.parametrize('status', [CandidateStatus.EXCLUDED, CandidateStatus.SELECTED])
@SVCs('invariant-clarification:SVC_CORE_APP_0002.3')  # noqa: WPS226
def test_proposal_requires_active_candidate(status: CandidateStatus) -> None:
    """Reject imported lifecycle statuses without resolving the question."""
    session = make_session(make_property(), make_candidates())
    question = question_for(session)
    proposed = make_candidate('C3', 'Keep a sorted set', 'true')
    before = session.to_dict()

    with pytest.raises(ValueError, match='proposed candidate must be active'):
        session.apply_answer(
            question.question_id,
            ClarificationAnswer.PROPOSE,
            proposed_candidate=proposed.with_status(status),
        )

    assert session.to_dict() == before


@pytest.mark.parametrize(
    ('candidate_id', 'diagnostic'),
    [(None, 'proposed candidate required'), ('C1', 'unique candidate ID required')],
)
@SVCs('invariant-clarification:SVC_CORE_APP_0002.3')
def test_proposal_requires_a_new_candidate(
    candidate_id: str | None,
    diagnostic: str,
) -> None:
    """Keep the live question and decisions unchanged after an invalid proposal."""
    session = make_session(make_property(), make_candidates())
    question = question_for(session)
    before = session.to_dict()
    proposed = (
        None
        if candidate_id is None
        else make_candidate(candidate_id, 'Return an empty list', 'result == []')
    )

    with pytest.raises(ValueError, match=diagnostic):
        session.apply_answer(
            question.question_id,
            ClarificationAnswer.PROPOSE,
            proposed_candidate=proposed,
        )

    assert session.to_dict() == before


@SVCs('invariant-clarification:SVC_CORE_APP_0002.3')
def test_late_answer_leaves_later_question() -> None:
    """Reject a late answer and leave the later question available to resolve."""
    session = make_session(
        make_property(),
        (*make_candidates(), make_candidate('C4', 'Allow either order', 'true')),
    )
    earlier = session.select_question(make_observations()[:1])
    assert earlier is not None
    session.apply_answer(earlier.question_id, ClarificationAnswer.ACCEPT)
    later = session.select_question(make_observations()[1:])
    assert later is not None
    before = session.to_dict()

    with pytest.raises(ValueError, match='question already resolved'):
        session.apply_answer(earlier.question_id, ClarificationAnswer.DEFER)

    assert session.to_dict() == before
    session.apply_answer(later.question_id, ClarificationAnswer.ACCEPT)
    assert session.current_question is None
    assert tuple(candidate.candidate_id for candidate in session.active_candidates) == (
        'C4',
    )


@SVCs('invariant-clarification:SVC_CORE_APP_0002.3')
def test_question_ids_are_scoped_to_session() -> None:
    """The first question in one session cannot be answered in another."""
    first, second = (
        ClarificationSession(
            project_id='demo',
            session_id=new_session_id(),
            property_spec=make_property(),
            candidates=make_candidates(),
        )
        for _ in range(2)
    )
    foreign_question = question_for(first)
    question_for(second)
    before = second.to_dict()

    with pytest.raises(ValueError, match='unknown question'):
        second.apply_answer(foreign_question.question_id, ClarificationAnswer.ACCEPT)

    assert second.to_dict() == before
