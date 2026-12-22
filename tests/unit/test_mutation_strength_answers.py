"""Verify clarification answer context and proposal conflict history."""

from dataclasses import replace

import pytest
from tests.unit.fixtures import (
    make_candidate,
    make_candidates,
    make_property,
    make_session,
    question_for,
)

from invariant_clarification.demo import duplicate_removal_session
from invariant_clarification.domain.enums import ClarificationAnswer
from invariant_clarification.session import ClarificationSession
from invariant_clarification.session.records import ClarificationDecision


def test_answer_records_current_property_context() -> None:
    """Keep a new decision's source, basis, and property at answer time."""
    session, question = duplicate_removal_session()
    property_before = session.property_spec

    decision = session.apply_answer(question.question_id, ClarificationAnswer.ACCEPT)

    assert decision.source == 'user'
    assert decision.basis == 'selected observation'
    assert decision.property_spec == property_before
    assert session.source_references == ('user',)


def test_source_references_keep_first_seen_order() -> None:
    """Track each answer source once without reordering earlier references."""
    session, question = duplicate_removal_session()
    for source in ('owner', 'owner', 'reviewer'):
        session.apply_answer(
            question.question_id,
            ClarificationAnswer.DEFER,
            source=source,
            basis='later',
        )

    assert session.source_references == ('owner', 'reviewer')


def test_accept_rejects_a_proposed_candidate() -> None:
    """Do not consume the open question when accept carries a new candidate."""
    session, question = duplicate_removal_session()
    proposal = replace(session.candidates[0], candidate_id='C3')

    with pytest.raises(ValueError, match='candidate requires a proposal answer'):
        session.apply_answer(
            question.question_id,
            ClarificationAnswer.ACCEPT,
            proposed_candidate=proposal,
        )

    assert session.current_question == question


def test_proposal_conflict_reference_round_trips() -> None:
    """Trace an excluded proposal to the earlier answer that contradicted it."""
    session = make_session(
        make_property(),
        (*make_candidates(), make_candidate('other', 'Allow either list', 'true')),
    )
    first_id = question_for(session).question_id
    session.apply_answer(first_id, ClarificationAnswer.ACCEPT)
    proposal = make_candidate(
        'contrary', 'Contradict first accepted observation', 'false'
    )

    decision = session.apply_answer(
        question_for(session).question_id,
        ClarificationAnswer.PROPOSE,
        proposed_candidate=proposal,
    )

    assert decision.excluded_candidate_ids == (proposal.candidate_id,)
    assert decision.conflicting_question_id == first_id
    assert (
        ClarificationDecision.from_dict(decision.to_dict()).conflicting_question_id
        == first_id
    )
    restored_session = ClarificationSession.from_dict(session.to_dict())
    assert restored_session.decisions[-1].conflicting_question_id == first_id
