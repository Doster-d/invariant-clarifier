"""Verify clarification answer context and proposal conflict history."""

from dataclasses import replace

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs

from invariant_clarification.demo import duplicate_removal_session
from invariant_clarification.domain.enums import ClarificationAnswer


@SVCs('invariant-clarification:SVC_CORE_APP_0002.3')
def test_answer_records_current_property_context() -> None:
    """Keep a new decision's source, basis, and property at answer time."""
    session, question = duplicate_removal_session()
    property_before = session.property_spec

    decision = session.apply_answer(question.question_id, ClarificationAnswer.ACCEPT)

    assert decision.source == 'user'
    assert decision.basis == 'selected observation'
    assert decision.property_spec == property_before
    assert session.source_references == ('user',)


@SVCs('invariant-clarification:SVC_CORE_APP_0002.3')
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


@SVCs('invariant-clarification:SVC_CORE_APP_0002.3')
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
