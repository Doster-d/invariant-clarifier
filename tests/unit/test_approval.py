"""Verify approved rule transitions."""

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.unit.fixtures import (
    make_candidates,
    make_observations,
    make_property,
    make_session,
)

from invariant_clarification.domain.enums import (
    CandidateStatus,
    ClarificationAnswer,
    PropertyStatus,
)

SVC_APPROVAL = 'SVC_CORE_0004'
NEXT_REVISION = 2


def _resolved_session():
    session = make_session(make_property(), make_candidates())
    question = session.select_question(make_observations())
    assert question is not None
    session.apply_answer(question.question_id, ClarificationAnswer.ACCEPT)
    return session, question


@SVCs('invariant-clarification:SVC_CORE_0004')
def test_approval_requires_resolved_question() -> None:
    """Do not approve a rule while clarification is still open."""
    session = make_session(make_property(), make_candidates())
    question = session.select_question(make_observations())
    assert question is not None

    with pytest.raises(ValueError, match='resolved'):
        session.approve_rule(
            candidate_id='C1',
            scope='lists with stable order',
            source='owner',
            basis='unresolved proposal',
            question_id=question.question_id,
        )


@SVCs('invariant-clarification:SVC_CORE_0004')
def test_approval_creates_revision() -> None:
    """Require explicit scope, source, and basis for rule approval."""
    session, question = _resolved_session()
    selected = next(
        candidate.candidate_id
        for candidate in session.candidates
        if candidate.status is CandidateStatus.ACTIVE
    )

    approval = session.approve_rule(
        candidate_id=selected,
        scope='lists with stable order',
        source='owner',
        basis='accepted control observation',
        question_id=question.question_id,
    )

    assert approval.property_revision == NEXT_REVISION
    assert session.property_spec.revision == NEXT_REVISION
    assert session.approvals == (approval,)
    assert session.property_spec.status is PropertyStatus.APPROVED
    assert any(
        candidate.candidate_id == approval.candidate_id
        and candidate.status is CandidateStatus.SELECTED
        for candidate in session.candidates
    )

    with pytest.raises(ValueError, match='scope'):
        session.approve_rule(
            candidate_id=selected,
            scope='',
            source='owner',
            basis='accepted control observation',
            question_id=question.question_id,
        )

    with pytest.raises(ValueError, match='approved'):
        session.select_question(make_observations())
