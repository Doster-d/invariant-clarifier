"""Apply earlier definite answers without rejecting compatible proposals."""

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
    CandidateConflictError,
    CandidateStatus,
    ClarificationAnswer,
    ClarificationSession,
    Observation,
    OracleCandidate,
    select_distinguishing_question,
)

_PROPOSE = ClarificationAnswer.PROPOSE
_ACTIVE_REQUIRED = 'active candidate'
_NEW = 'proposed'


def _propose_after_answer(proposed: OracleCandidate) -> ClarificationSession:
    other = make_candidate('other', 'Allow either list', 'true')
    session = make_session(make_property(), (*make_candidates(), other))
    first = question_for(session)
    session.apply_answer(first.question_id, ClarificationAnswer.ACCEPT)
    later = question_for(session)
    session.apply_answer(later.question_id, _PROPOSE, proposed_candidate=proposed)
    return session


@pytest.mark.parametrize(
    'proposed',
    [
        make_candidate(_NEW, 'Keep unique values', 'result == [1, 3]'),
        replace(
            make_candidates()[0], candidate_id=_NEW, sufficiency_expression='false'
        ),
        replace(
            make_candidates()[0], candidate_id=_NEW, applicability_expression='false'
        ),
        make_candidate(_NEW, 'Read an unavailable field', 'result.flag == true'),
    ],
    ids=['compatible', 'insufficient', 'inapplicable', 'evaluation-error'],
)
@SVCs(
    'invariant-clarification:SVC_CORE_0005',  # noqa: WPS226
    'invariant-clarification:SVC_CORE_APP_0002.3',
)
def test_proposal_survives_without_opposition(proposed: OracleCandidate) -> None:
    """Restore the proposal without reopening the earlier accepted example."""
    session = _propose_after_answer(proposed)
    restored = ClarificationSession.from_dict(session.to_dict())
    assert proposed in restored.active_candidates
    assert restored.decisions[-1].excluded_candidate_ids == ()
    assert restored.select_question((make_observations()[1],)) is None


@SVCs(
    'invariant-clarification:SVC_CORE_0004',
    'invariant-clarification:SVC_CORE_0005',
)
def test_legacy_conflict_cannot_be_approved() -> None:
    """Keep the original record but prevent approval or a duplicate question."""
    legacy_snapshot = _legacy_snapshot()
    restored = ClarificationSession.from_dict(legacy_snapshot)
    assert restored.to_dict() == legacy_snapshot
    assert restored.candidates[-1].status is CandidateStatus.EXCLUDED
    with pytest.raises(ValueError, match=_ACTIVE_REQUIRED):
        restored.approve_rule(
            candidate_id=_NEW,
            scope=restored.property_spec.scope,
            source='reviewer',
            basis='new suggestion',
            question_id=restored.questions[-1].question_id,
        )
    assert restored.select_question((restored.questions[0].observation,)) is None
    assert restored.decisions[0].answer is ClarificationAnswer.ACCEPT


def _legacy_snapshot(*, answer: ClarificationAnswer | None = None):
    """Recreate a historical proposal that was not checked on prior answers."""
    proposed = make_candidate(_NEW, 'Only the original input', 'size(input) == 4')
    session = _propose_after_answer(proposed)
    if answer is not None:
        question = session.select_question(
            (Observation.from_value({'input': [1, 3, 3], 'result': [1, 3]}),)
        )
        assert question is not None
        session.apply_answer(question.question_id, answer)
    # The original proposal also rejected the earlier accepted example. Both
    # predicates reject the new output, so the recorded last question is valid.
    original = replace(session.candidates[-1], predicate_expression='false')
    return {
        **session.to_dict(),
        'candidates': [
            entry.to_dict() for entry in (*session.candidates[:-1], original)
        ],
        'decisions': [
            replace(entry, property_spec=None).to_dict() for entry in session.decisions
        ],
    }


@SVCs('invariant-clarification:SVC_CORE_0003', 'invariant-clarification:SVC_CORE_0005')
def test_legacy_question_survives_deferral() -> None:
    """Keep the original question evidence even if replay now excludes a proposal."""
    restored = ClarificationSession.from_dict(
        _legacy_snapshot(answer=ClarificationAnswer.DEFER)
    )
    recorded = restored.current_question
    assert recorded is not None
    restored.apply_answer(recorded.question_id, ClarificationAnswer.DEFER)
    restored = ClarificationSession.from_dict(restored.to_dict())
    assert restored.current_question == recorded
    assert restored.candidates[-1].status is CandidateStatus.EXCLUDED


@SVCs('invariant-clarification:SVC_CORE_0005')
def test_replay_conflict_preserves_history() -> None:
    """Reading is safe, but a search must not persist a set with no eligible rule."""
    snapshot = _legacy_snapshot(answer=ClarificationAnswer.REJECT)
    restored = ClarificationSession.from_dict(snapshot)
    with pytest.raises(CandidateConflictError, match=_ACTIVE_REQUIRED):
        restored.select_question(make_observations())
    with pytest.raises(CandidateConflictError, match=_ACTIVE_REQUIRED):
        select_distinguishing_question(restored.active_candidates, make_observations())
    assert restored.to_dict() == snapshot


def test_no_active_candidates_is_a_conflict() -> None:
    """Do not report an empty search when all interpretations were excluded."""
    excluded = tuple(
        candidate.with_status(CandidateStatus.EXCLUDED)
        for candidate in make_candidates()
    )
    with pytest.raises(CandidateConflictError, match=_ACTIVE_REQUIRED):
        make_session(make_property(), excluded)
