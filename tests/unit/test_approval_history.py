"""Verify that saved clarification decisions support approval."""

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
    PropertyStatus,
)
from invariant_clarification.domain.types import JsonObject
from invariant_clarification.session import ClarificationSession

_CANDIDATE = 'candidate_id'
_RESOLUTION_ERROR = 'approval does not match a resolved question'


@pytest.mark.parametrize(
    ('answer', 'claimed_open'),
    [
        pytest.param(None, False, id='closed-without-answer'),
        pytest.param(ClarificationAnswer.DEFER, False, id='closed-after-deferral'),
        pytest.param(ClarificationAnswer.ACCEPT, True, id='open-after-resolution'),
    ],
)
@SVCs('invariant-clarification:SVC_CORE_0005')  # noqa: WPS226
def test_restore_rejects_incoherent_question(
    answer: ClarificationAnswer | None,
    *,
    claimed_open: bool,
) -> None:
    """Reject saved question states that disagree with the actual decisions."""
    session = make_session(make_property(), make_candidates())
    question = question_for(session)
    if answer is not None:
        session.apply_answer(question.question_id, answer)
    snapshot = {
        **session.to_dict(),
        'questions': [{**question.to_dict(), 'open': claimed_open}],
        'current_question_id': None,
    }

    with pytest.raises(ValueError, match='question state does not match'):
        ClarificationSession.from_dict(snapshot)


@SVCs(
    'invariant-clarification:SVC_CORE_0003',
    'invariant-clarification:SVC_CORE_0005',
)
def test_restore_preserves_deferred_question() -> None:
    """Re-select the deferred question and approve after a resolving answer."""
    session = make_session(make_property(), make_candidates())
    question = question_for(session)
    session.apply_answer(question.question_id, ClarificationAnswer.DEFER)
    restored = ClarificationSession.from_dict(session.to_dict())

    assert question_for(restored) == question
    assert restored.revision == session.revision

    restored.apply_answer(question.question_id, ClarificationAnswer.ACCEPT)
    restored = ClarificationSession.from_dict(restored.to_dict())
    approval = restored.approve_rule(
        candidate_id=restored.active_candidates[0].candidate_id,
        scope='one list operation',
        source='owner',
        basis='accepted observation',
        question_id=question.question_id,
    )

    assert tuple(decision.answer for decision in restored.decisions) == (
        ClarificationAnswer.DEFER,
        ClarificationAnswer.ACCEPT,
    )
    assert restored.property_spec.status is PropertyStatus.APPROVED
    assert approval.observation == question.observation


@SVCs('invariant-clarification:SVC_CORE_0004')
def test_approval_is_only_for_active_candidates() -> None:
    """Reject the excluded candidate and refuse a second approval."""
    session = make_session(make_property(), make_candidates())
    question = question_for(session)
    decision = session.apply_answer(question.question_id, ClarificationAnswer.ACCEPT)
    approval_request = {
        _CANDIDATE: session.active_candidates[0].candidate_id,
        'scope': 'one list operation',
        'source': 'owner',
        'basis': 'accepted observation',
        'question_id': question.question_id,
    }

    before = session.to_dict()
    with pytest.raises(ValueError, match='active candidate'):
        session.approve_rule(
            **{**approval_request, _CANDIDATE: decision.excluded_candidate_ids[0]},
        )
    assert session.to_dict() == before

    session.approve_rule(**approval_request)
    before = session.to_dict()
    with pytest.raises(ValueError, match='property already approved'):
        session.approve_rule(**approval_request)
    assert session.to_dict() == before


@pytest.fixture
def approved_session() -> ClarificationSession:
    """Resolve two questions, then approve an interpretation that stayed active."""
    session = make_session(
        make_property(),
        (*make_candidates(), make_candidate('C4', 'Allow either outcome', 'true')),
    )
    earlier = session.select_question(make_observations()[1:])
    assert earlier is not None
    session.apply_answer(earlier.question_id, ClarificationAnswer.ACCEPT)
    question = question_for(session)
    proposed = make_candidate('C3', 'Return the sorted set', 'result == [1, 2, 3]')
    session.apply_answer(
        question.question_id,
        ClarificationAnswer.PROPOSE,
        proposed_candidate=proposed,
    )
    session.approve_rule(
        candidate_id='C2',
        scope='batches with repeated values',
        source='owner',
        basis='removed all repeated values',
        question_id=question.question_id,
    )
    return session


@pytest.mark.parametrize(
    ('changed_snapshot', 'changed_approval', 'diagnostic'),
    [
        pytest.param(
            {'questions': [], 'decisions': []},
            {},
            _RESOLUTION_ERROR,
            id='missing-question-and-decision',
        ),
        pytest.param(
            {},
            {'question_id': 'unknown'},
            _RESOLUTION_ERROR,
            id='unrelated-question',
        ),
        pytest.param(
            {},
            {'observation': {'result': []}},
            _RESOLUTION_ERROR,
            id='different-observation',
        ),
        pytest.param(
            {},
            {'observation': {'input': [1, 2, 2, 3], 'result': [True, 2, 3]}},
            _RESOLUTION_ERROR,
            id='integer-replaced-with-boolean',
        ),
        pytest.param(
            {},
            {'observation': {'input': [1, 2, 2, 3], 'result': [1.0, 2, 3]}},
            _RESOLUTION_ERROR,
            id='integer-replaced-with-float',
        ),
        pytest.param(
            {'approvals': []},
            {},
            'approval history does not match the property status',
            id='missing-approval',
        ),
    ],
)
@SVCs('invariant-clarification:SVC_CORE_0005')
def test_restore_rejects_untraced_approval(
    approved_session: ClarificationSession,
    changed_snapshot: JsonObject,
    changed_approval: JsonObject,
    diagnostic: str,
) -> None:
    """An approval cannot survive loss or replacement of its supporting evidence."""
    approval = {**approved_session.approvals[0].to_dict(), **changed_approval}
    snapshot = {
        **approved_session.to_dict(),
        'approvals': [approval],
        **changed_snapshot,
    }

    with pytest.raises(ValueError, match=diagnostic):
        ClarificationSession.from_dict(snapshot)


@pytest.mark.parametrize('legacy', [False, True])
@SVCs('invariant-clarification:SVC_CORE_0005')
def test_restore_keeps_traced_approval(
    approved_session: ClarificationSession,
    *,
    legacy: bool,
) -> None:
    """A proposal can support approval even before proposal IDs were persisted."""
    snapshot = approved_session.to_dict()
    if legacy:
        saved_decision = {
            field: entry
            for field, entry in approved_session.decisions[-1].to_dict().items()
            if field != 'proposed_candidate_id'
        }
        snapshot = {
            **snapshot,
            'decisions': [approved_session.decisions[0].to_dict(), saved_decision],
        }

    restored = ClarificationSession.from_dict(snapshot)

    assert restored.approvals == approved_session.approvals
    assert restored.approvals[0].observation == restored.questions[-1].observation
    assert restored.decisions[-1].answer is ClarificationAnswer.PROPOSE
    assert restored.current_question is None
    assert restored.property_spec.scope == 'batches with repeated values'


@pytest.mark.parametrize(
    ('changed_approval', 'forge_selected', 'diagnostic'),
    [
        (
            {_CANDIDATE: 'C1', 'rule': 'Keep one copy of each value'},
            False,
            'approval candidate must be selected',
        ),
        (
            {_CANDIDATE: 'C1', 'rule': 'Keep one copy of each value'},
            True,
            'approval candidate was excluded',
        ),
        ({'rule': 'Return a random value'}, False, 'approval rule does not match'),
        ({'property_revision': 3}, False, 'approval does not match the property'),
        ({'scope': 'all outputs'}, False, 'approval does not match the property'),
    ],
)
@SVCs('invariant-clarification:SVC_CORE_0005')
def test_restore_rejects_mismatched_rule(
    approved_session: ClarificationSession,
    changed_approval: JsonObject,
    *,
    forge_selected: bool,
    diagnostic: str,
) -> None:
    """Approval cannot be detached from the selected rule or approved property."""
    approval = {**approved_session.approvals[0].to_dict(), **changed_approval}
    snapshot = {**approved_session.to_dict(), 'approvals': [approval]}
    if forge_selected:
        snapshot = {
            **snapshot,
            'candidates': [
                candidate.with_status(CandidateStatus.SELECTED).to_dict()
                if candidate.candidate_id == 'C1'
                else candidate.to_dict()
                for candidate in approved_session.candidates
            ],
        }

    with pytest.raises(ValueError, match=diagnostic):
        ClarificationSession.from_dict(snapshot)
