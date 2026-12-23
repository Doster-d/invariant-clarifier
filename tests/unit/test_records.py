"""Cover session record serialization and validation boundaries."""

from collections.abc import Callable
from typing import cast

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.unit.fixtures import (
    make_candidates,
    make_property,
    make_session,
    question_for,
)

from invariant_clarification.domain.enums import ClarificationAnswer, Verdict
from invariant_clarification.domain.evaluation import Evaluation
from invariant_clarification.domain.observation import Observation
from invariant_clarification.domain.types import JsonObject
from invariant_clarification.session.records import (
    ApprovedRule,
    ClarificationDecision,
    DistinguishingQuestion,
    EvaluatedObservation,
)

_OBSERVATION = Observation.from_value({'result': [1, 2, 3]})
_CANDIDATE_ID = 'C1'
_OTHER_ID = 'C2'
_EVALUATION = Evaluation(candidate_id=_CANDIDATE_ID, verdict=Verdict.P)
_OPPOSITION = Evaluation(candidate_id=_OTHER_ID, verdict=Verdict.F)
_QUESTION_ID = 'q1'
_OWNER_SOURCE = 'owner'
_EXCLUDED = 'excluded_candidate_ids'
_SOURCE_KEY = 'source'


@SVCs('invariant-clarification:SVC_CORE_0005')  # noqa: WPS226
def test_decision_round_trip() -> None:
    """Restore a clarification decision from its serialized form."""
    decision = ClarificationDecision(
        question_id=_QUESTION_ID,
        answer=ClarificationAnswer.ACCEPT,
        source=_OWNER_SOURCE,
        basis='observation',
        excluded_candidate_ids=('C2',),
    )
    assert ClarificationDecision.from_dict(decision.to_dict()) == decision


@SVCs('invariant-clarification:SVC_CORE_0005')
def test_legacy_proposal_keeps_absent_id() -> None:
    """Do not invent a proposed candidate ID for legacy decisions."""
    snapshot = {
        'question_id': _QUESTION_ID,
        'answer': ClarificationAnswer.PROPOSE.value,
        _SOURCE_KEY: _OWNER_SOURCE,
        'basis': 'alternate rule',
        _EXCLUDED: [],
    }

    decision = ClarificationDecision.from_dict(snapshot)

    assert decision.proposed_candidate_id is None
    assert decision.to_dict() == snapshot


def test_evaluation_copies_diagnostics() -> None:
    """Keep caller-owned diagnostics outside the frozen record."""
    diagnostics = ['detail']
    evaluation = Evaluation(
        candidate_id=_CANDIDATE_ID,
        verdict=Verdict.P,
        diagnostics=cast(tuple[str, ...], diagnostics),
    )

    diagnostics.append('changed')

    assert evaluation.diagnostics == ('detail',)


def test_records_copy_nested_collections() -> None:
    """Keep caller-owned record collections outside frozen records."""
    evaluations = [_EVALUATION, _OPPOSITION]
    question = DistinguishingQuestion(
        question_id=_QUESTION_ID,
        observation=_OBSERVATION,
        evaluations=cast(tuple[Evaluation, ...], evaluations),
        score=1,
    )
    excluded_candidate_ids = [_OTHER_ID]
    decision = ClarificationDecision(
        question_id=_QUESTION_ID,
        answer=ClarificationAnswer.ACCEPT,
        source=_OWNER_SOURCE,
        basis='observation',
        excluded_candidate_ids=cast(tuple[str, ...], excluded_candidate_ids),
    )

    evaluations.clear()
    excluded_candidate_ids.append('C3')

    assert question.evaluations == (_EVALUATION, _OPPOSITION)
    assert decision.excluded_candidate_ids == (_OTHER_ID,)


@SVCs('invariant-clarification:SVC_CORE_0005')
def test_approved_rule_round_trip() -> None:
    """Restore an approved rule from its serialized form."""
    approval = ApprovedRule(
        candidate_id=_CANDIDATE_ID,
        rule='keep one value',
        property_revision=2,
        scope='list operation',
        source=_OWNER_SOURCE,
        basis='accepted observation',
        question_id=_QUESTION_ID,
        observation=_OBSERVATION,
    )
    assert ApprovedRule.from_dict(approval.to_dict()) == approval


@pytest.mark.parametrize(
    ('decoder', 'source', 'error', 'diagnostic'),
    [
        (DistinguishingQuestion.from_dict, {}, TypeError, 'evaluations list'),
        (
            DistinguishingQuestion.from_dict,
            {'evaluations': [], 'score': 1, 'open': 'yes'},
            TypeError,
            'open boolean',
        ),
        (
            DistinguishingQuestion.from_dict,
            {'evaluations': [], 'score': 0, 'open': True},
            ValueError,
            'positive score',
        ),
        (
            EvaluatedObservation.from_dict,
            {'evaluations': [], 'score': -1},
            ValueError,
            'non-negative score',
        ),
        (ClarificationDecision.from_dict, {'answer': 1}, TypeError, 'answer string'),
        (
            ClarificationDecision.from_dict,
            {
                'answer': ClarificationAnswer.ACCEPT.value,
                'question_id': '',
                _SOURCE_KEY: _OWNER_SOURCE,
                'basis': 'basis',
                _EXCLUDED: [],
            },
            ValueError,
            'question_id required',
        ),
        (
            ApprovedRule.from_dict,
            {'property_revision': True},
            TypeError,
            'property revision',
        ),
    ],
)
@SVCs('invariant-clarification:SVC_CORE_0005')
def test_records_reject_invalid_wire_fields(
    decoder: Callable[[JsonObject], object],
    source: object,
    error: type[Exception],
    diagnostic: str,
) -> None:
    """Reject malformed wire fields with their existing diagnostic and type."""
    with pytest.raises(error, match=diagnostic):
        decoder(cast(JsonObject, source))


@pytest.mark.parametrize(
    ('changed_fields', 'error', 'diagnostic'),
    [
        ({_SOURCE_KEY: False}, TypeError, 'source string required'),
        (
            {'proposed_candidate_id': 'C3'},
            ValueError,
            'proposed candidate ID requires a proposal',
        ),
        (
            {_EXCLUDED: _OTHER_ID},
            TypeError,
            'excluded_candidate_ids sequence',
        ),
        ({_EXCLUDED: [1]}, TypeError, 'excluded_candidate_ids sequence'),
    ],
)
@SVCs('invariant-clarification:SVC_CORE_0005')
def test_decision_rejects_invalid_evidence(
    changed_fields: JsonObject,
    error: type[Exception],
    diagnostic: str,
) -> None:
    """Do not restore an answered question with malformed decision evidence."""
    session = make_session(make_property(), make_candidates())
    question = question_for(session)
    decision = session.apply_answer(question.question_id, ClarificationAnswer.ACCEPT)

    with pytest.raises(error, match=diagnostic):
        ClarificationDecision.from_dict({**decision.to_dict(), **changed_fields})
