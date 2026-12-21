"""Verify approved rule transitions."""

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.unit.fixtures import (
    make_candidate,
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
from invariant_clarification.session import ClarificationSession
from invariant_clarification.session.records import DistinguishingQuestion

_APPROVAL_SCOPE = 'lists with stable order'
_APPROVAL_SOURCE = 'owner'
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
            scope=_APPROVAL_SCOPE,
            source=_APPROVAL_SOURCE,
            basis='unresolved proposal',
            question_id=question.question_id,
        )


def _session_with_active_pair() -> tuple[ClarificationSession, DistinguishingQuestion]:
    agreeing_candidate = make_candidate('C3', 'Accept the original order', 'true')
    session = make_session(make_property(), (*make_candidates(), agreeing_candidate))
    earlier = session.select_question(make_observations()[:1])
    assert earlier is not None
    session.apply_answer(earlier.question_id, ClarificationAnswer.ACCEPT)
    return session, earlier


@SVCs('invariant-clarification:SVC_CORE_0004')
def test_approval_blocks_later_open_question() -> None:
    """Keep the session unchanged if a later clarification still needs an answer."""
    session, earlier = _session_with_active_pair()
    assert session.select_question(make_observations()[1:]) is not None
    before_approval = session.to_dict()

    with pytest.raises(ValueError, match='resolved'):
        session.approve_rule(
            candidate_id='C1',
            scope=_APPROVAL_SCOPE,
            source=_APPROVAL_SOURCE,
            basis='earlier accepted observation',
            question_id=earlier.question_id,
        )

    assert session.to_dict() == before_approval


def test_restored_approval_blocks_later_answer() -> None:
    """Keep the saved question without letting answers change the approval."""
    session, earlier = _session_with_active_pair()
    draft = session.draft()
    later = draft.select_question(make_observations()[1:])
    assert later is not None
    session.approve_rule(
        candidate_id='C1',
        scope=_APPROVAL_SCOPE,
        source=_APPROVAL_SOURCE,
        basis='earlier accepted observation',
        question_id=earlier.question_id,
    )
    # Older sessions could approve the previous question without closing the latest.
    snapshot = {
        **session.to_dict(),
        'revision': draft.revision + 1,
        'questions': [question.to_dict() for question in draft.questions],
        'evaluated_observations': [
            evaluated.to_dict() for evaluated in draft.evaluated_observations
        ],
        'current_question_id': later.question_id,
    }
    session = ClarificationSession.from_dict(snapshot)
    assert session.current_question == later

    with pytest.raises(ValueError, match='approved property'):
        session.apply_answer(later.question_id, ClarificationAnswer.ACCEPT)

    assert session.to_dict() == snapshot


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
        scope=_APPROVAL_SCOPE,
        source=_APPROVAL_SOURCE,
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
            source=_APPROVAL_SOURCE,
            basis='accepted control observation',
            question_id=question.question_id,
        )

    with pytest.raises(ValueError, match='approved'):
        session.select_question(make_observations())


@pytest.mark.parametrize('bad_revision', [0, -1])
def test_restore_rejects_bad_approval_revision(bad_revision: int) -> None:
    """Reject impossible rule revisions when restoring a saved approval."""
    session, question = _resolved_session()
    approval = session.approve_rule(
        candidate_id='C2',
        scope=_APPROVAL_SCOPE,
        source=_APPROVAL_SOURCE,
        basis='accepted observation',
        question_id=question.question_id,
    )
    saved_approval = {**approval.to_dict(), 'property_revision': bad_revision}
    snapshot = {**session.to_dict(), 'approvals': [saved_approval]}

    with pytest.raises(ValueError, match='positive revision'):
        type(session).from_dict(snapshot)
