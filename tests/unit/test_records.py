"""Cover session record serialization and validation boundaries."""

import pytest

from invariant_clarification.domain.enums import ClarificationAnswer, Verdict
from invariant_clarification.domain.evaluation import Evaluation
from invariant_clarification.domain.observation import Observation
from invariant_clarification.session.records import (
    ApprovedRule,
    ClarificationDecision,
    DistinguishingQuestion,
    EvaluatedObservation,
    as_object,
)

_OBSERVATION = Observation.from_value({'result': [1, 2, 3]})
_EVALUATION = Evaluation(candidate_id='C1', verdict=Verdict.P)


def test_question_round_trip() -> None:
    """Restore a distinguishing question from its serialized form."""
    question = DistinguishingQuestion(
        question_id='q1',
        observation=_OBSERVATION,
        evaluations=(_EVALUATION,),
        score=1,
    )
    assert DistinguishingQuestion.from_dict(question.to_dict()) == question


def test_evaluated_observation_round_trip() -> None:
    """Restore an evaluated observation from its serialized form."""
    record = EvaluatedObservation(
        observation=_OBSERVATION,
        evaluations=(_EVALUATION,),
        score=0,
    )
    assert EvaluatedObservation.from_dict(record.to_dict()) == record


def test_decision_round_trip() -> None:
    """Restore a clarification decision from its serialized form."""
    decision = ClarificationDecision(
        question_id='q1',
        answer=ClarificationAnswer.ACCEPT,
        source='owner',
        basis='observation',
        excluded_candidate_ids=('C2',),
    )
    assert ClarificationDecision.from_dict(decision.to_dict()) == decision


def test_approved_rule_round_trip() -> None:
    """Restore an approved rule from its serialized form."""
    approval = ApprovedRule(
        candidate_id='C1',
        rule='keep one value',
        property_revision=2,
        scope='list operation',
        source='owner',
        basis='accepted observation',
        question_id='q1',
        observation=_OBSERVATION,
    )
    assert ApprovedRule.from_dict(approval.to_dict()) == approval


def test_records_reject_invalid_shapes() -> None:
    """Reject invalid collection, score, and record shapes."""
    with pytest.raises(TypeError, match='object'):
        as_object([])
    with pytest.raises(TypeError, match='evaluations list'):
        DistinguishingQuestion.from_dict({'score': 1, 'open': True})  # noqa: WPS226
    with pytest.raises(TypeError, match='open boolean'):
        DistinguishingQuestion.from_dict({'evaluations': [], 'score': 1, 'open': 'yes'})
    with pytest.raises(ValueError, match='positive score'):
        DistinguishingQuestion.from_dict({'evaluations': [], 'score': 0, 'open': True})
    with pytest.raises(ValueError, match='non-negative score'):
        EvaluatedObservation.from_dict({'evaluations': [], 'score': -1})


def test_records_reject_invalid_text_and_revision() -> None:
    """Reject invalid decision text and approval revisions."""
    with pytest.raises(TypeError, match='answer string'):
        ClarificationDecision.from_dict({'answer': 1})
    with pytest.raises(ValueError, match='question_id required'):
        ClarificationDecision.from_dict(
            {
                'answer': ClarificationAnswer.ACCEPT.value,
                'question_id': '',
                'source': 'owner',
                'basis': 'basis',
                'excluded_candidate_ids': [],
            },
        )
    with pytest.raises(TypeError, match='property revision'):
        ApprovedRule.from_dict({'property_revision': True})
