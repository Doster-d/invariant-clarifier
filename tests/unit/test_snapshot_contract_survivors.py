"""Check explicit snapshot fields and the provenance of recorded history."""

from dataclasses import replace

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.unit.fixtures import (
    make_candidate,
    make_candidates,
    make_property,
    make_session,
    question_for,
)

from invariant_clarification.domain.enums import ClarificationAnswer, Verdict
from invariant_clarification.domain.evaluation import Evaluation
from invariant_clarification.session import ClarificationSession

_PROPOSAL_ID = 'new-rule'


@pytest.fixture
def conflicted_proposal() -> ClarificationSession:
    """Record an answer followed by a proposal it rules out."""
    permissive = make_candidate('either', 'Allow either list', 'true')
    session = make_session(make_property(), (*make_candidates(), permissive))
    first = question_for(session)
    session.apply_answer(first.question_id, ClarificationAnswer.ACCEPT)
    second = question_for(session)
    session.apply_answer(
        second.question_id,
        ClarificationAnswer.PROPOSE,
        proposed_candidate=make_candidate(_PROPOSAL_ID, 'Reject both lists', 'false'),
    )
    return session


@SVCs('invariant-clarification:SVC_CORE_0005')  # noqa: WPS226
def test_snapshot_writes_open_question_id() -> None:
    """Write the reference explicitly instead of relying on legacy inference."""
    session = make_session(make_property(), make_candidates())
    question = question_for(session)

    assert session.to_dict()['current_question_id'] == question.question_id


@SVCs('invariant-clarification:SVC_CORE_0005')
def test_snapshot_rejects_unrecorded_source() -> None:
    """A matching first source cannot justify an extra reference."""
    session = make_session(make_property(), make_candidates())
    question = question_for(session)
    session.apply_answer(
        question.question_id, ClarificationAnswer.ACCEPT, source='owner'
    )
    snapshot = {**session.to_dict(), 'source_references': ['owner', 'reviewer']}

    with pytest.raises(ValueError, match='source references'):
        ClarificationSession.from_dict(snapshot)


@SVCs('invariant-clarification:SVC_CORE_0005')
def test_conflicted_proposal_excludes_only_itself(
    conflicted_proposal: ClarificationSession,
) -> None:
    """A legacy decision without a proposal ID still has to exclude its addition."""
    definite, proposal = conflicted_proposal.decisions
    forged = replace(
        proposal,
        proposed_candidate_id=None,
        excluded_candidate_ids=definite.excluded_candidate_ids,
    )
    snapshot = {
        **conflicted_proposal.to_dict(),
        'decisions': [definite.to_dict(), forged.to_dict()],
    }

    with pytest.raises(ValueError, match='excluded proposal'):
        ClarificationSession.from_dict(snapshot)


@SVCs('invariant-clarification:SVC_CORE_0005')
def test_question_rejects_preproposal_evaluation(
    conflicted_proposal: ClarificationSession,
) -> None:
    """Legacy exclusion does not let the proposal appear in older selections."""
    definite, proposal = conflicted_proposal.decisions
    proposal = replace(
        proposal,
        property_spec=None,
        conflicting_question_id=None,
        excluded_candidate_ids=(),
    )
    first, second = conflicted_proposal.questions
    first = replace(
        first, evaluations=(*first.evaluations, Evaluation(_PROPOSAL_ID, Verdict.U))
    )
    snapshot = {
        **conflicted_proposal.to_dict(),
        'decisions': [definite.to_dict(), proposal.to_dict()],
        'questions': [first.to_dict(), second.to_dict()],
    }

    with pytest.raises(ValueError, match='active candidates at selection'):
        ClarificationSession.from_dict(snapshot)
