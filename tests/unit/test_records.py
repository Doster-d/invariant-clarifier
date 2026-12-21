"""Cover session record serialization and validation boundaries."""
# flake8: noqa: WPS202

from typing import cast

import pytest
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
    as_object,
)

_OBSERVATION = Observation.from_value({'result': [1, 2, 3]})
_EVALUATION = Evaluation(candidate_id='C1', verdict=Verdict.P)
_QUESTION_ID = 'q1'
_OWNER_SOURCE = 'owner'


def test_question_round_trip() -> None:
    """Restore a distinguishing question from its serialized form."""
    question = DistinguishingQuestion(
        question_id=_QUESTION_ID,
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
        question_id=_QUESTION_ID,
        answer=ClarificationAnswer.ACCEPT,
        source=_OWNER_SOURCE,
        basis='observation',
        excluded_candidate_ids=('C2',),
    )
    assert ClarificationDecision.from_dict(decision.to_dict()) == decision


def test_legacy_proposal_keeps_absent_id() -> None:
    """Do not invent a proposed candidate ID for legacy decisions."""
    snapshot = {
        'question_id': _QUESTION_ID,
        'answer': ClarificationAnswer.PROPOSE.value,
        'source': _OWNER_SOURCE,
        'basis': 'alternate rule',
        'excluded_candidate_ids': [],
    }

    decision = ClarificationDecision.from_dict(snapshot)

    assert decision.proposed_candidate_id is None
    assert decision.to_dict() == snapshot


def test_evaluation_copies_diagnostics() -> None:
    """Keep caller-owned diagnostics outside the frozen record."""
    diagnostics = ['detail']
    evaluation = Evaluation(
        candidate_id='C1',
        verdict=Verdict.P,
        diagnostics=cast(tuple[str, ...], diagnostics),
    )

    diagnostics.append('changed')

    assert evaluation.diagnostics == ('detail',)


def test_records_copy_nested_collections() -> None:
    """Keep caller-owned record collections outside frozen records."""
    evaluations = [_EVALUATION]
    question = DistinguishingQuestion(
        question_id=_QUESTION_ID,
        observation=_OBSERVATION,
        evaluations=cast(tuple[Evaluation, ...], evaluations),
        score=1,
    )
    excluded_candidate_ids = ['C2']
    decision = ClarificationDecision(
        question_id=_QUESTION_ID,
        answer=ClarificationAnswer.ACCEPT,
        source=_OWNER_SOURCE,
        basis='observation',
        excluded_candidate_ids=cast(tuple[str, ...], excluded_candidate_ids),
    )

    evaluations.clear()
    excluded_candidate_ids.append('C3')

    assert question.evaluations == (_EVALUATION,)
    assert decision.excluded_candidate_ids == ('C2',)


def test_approved_rule_round_trip() -> None:
    """Restore an approved rule from its serialized form."""
    approval = ApprovedRule(
        candidate_id='C1',
        rule='keep one value',
        property_revision=2,
        scope='list operation',
        source=_OWNER_SOURCE,
        basis='accepted observation',
        question_id=_QUESTION_ID,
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
                'source': _OWNER_SOURCE,
                'basis': 'basis',
                'excluded_candidate_ids': [],
            },
        )
    with pytest.raises(TypeError, match='property revision'):
        ApprovedRule.from_dict({'property_revision': True})


@pytest.mark.parametrize(
    ('changed_fields', 'error', 'diagnostic'),
    [
        ({'source': False}, TypeError, 'source string required'),
        (
            {'proposed_candidate_id': 'C3'},
            ValueError,
            'proposed candidate ID requires a proposal',
        ),
        (
            {'excluded_candidate_ids': 'C2'},
            TypeError,
            'excluded_candidate_ids sequence',
        ),
        ({'excluded_candidate_ids': [1]}, TypeError, 'excluded_candidate_ids sequence'),
    ],
)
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
