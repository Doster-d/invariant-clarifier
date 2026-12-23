"""Verify stored split scores and their unchanged wire shape."""

import json
from collections import Counter
from typing import cast

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st
from reqstool_python_decorators.decorators.decorators import SVCs

from invariant_clarification import Evaluation, Observation, Verdict
from invariant_clarification.domain.types import JsonObject, JsonValue
from invariant_clarification.session.records import (
    DistinguishingQuestion,
    EvaluatedObservation,
)
from invariant_clarification.session.selection import select_from_evaluated

_QUESTION_ID = 'q1'
_SCORE = 'score'
_OBSERVATION = Observation.from_value({'result': [True, 1, 1.0]})
_POSITIVE = Evaluation('C1', Verdict.P)
_OPPOSITION = Evaluation('C2', Verdict.F)
_SPLIT = (_POSITIVE, _OPPOSITION)
_MAX_EXAMPLES = 50
_MAX_VERDICTS = 12
_MIXED_VERDICTS = (
    Verdict.P,
    Verdict.F,
    Verdict.F,
    Verdict.NA,
    Verdict.U,
    Verdict.ERROR,
)
_LEGACY_QUESTION = (
    '{"question_id":"q1","observation":{"result":[true,1,1.0]},'
    '"evaluations":[{"candidate_id":"C1","verdict":"P"},'
    '{"candidate_id":"C2","verdict":"F"}],"score":1,"open":true}'
)


def _expected_pairs(verdicts: list[Verdict]) -> int:
    counts = Counter(verdicts)
    positive, negative = counts[Verdict.P], counts[Verdict.F]
    return (positive + negative - abs(positive - negative)) // 2


@SVCs('invariant-clarification:SVC_CORE_0005')  # noqa: WPS226
def test_legacy_question_keeps_canonical_json() -> None:
    """Keep the flat question shape and exact nested JSON scalar types."""
    question = DistinguishingQuestion.from_dict(
        cast(JsonObject, json.loads(_LEGACY_QUESTION))
    )

    assert json.dumps(question.to_dict(), separators=(',', ':')) == (
        '{"question_id":"q1","observation":{"result":[true,1,1.0]},'
        '"evaluations":[{"candidate_id":"C1","verdict":"P","diagnostics":[],'
        '"applicable":null,"sufficient":null},{"candidate_id":"C2","verdict":"F",'
        '"diagnostics":[],"applicable":null,"sufficient":null}],'
        '"score":1,"open":true}'
    )
    assert DistinguishingQuestion.from_dict(question.to_dict()) == question


@SVCs('invariant-clarification:SVC_CORE_0005')
@pytest.mark.parametrize('bad_score', [True, 1.0, 1.5, 999])
@pytest.mark.parametrize(
    'record',
    [
        DistinguishingQuestion(_QUESTION_ID, _OBSERVATION, _SPLIT, score=1),
        EvaluatedObservation(_OBSERVATION, _SPLIT, score=1),
    ],
    ids=['question', 'observation'],
)
def test_restored_split_rejects_wrong_score(
    record: DistinguishingQuestion | EvaluatedObservation,
    bad_score: JsonValue,
) -> None:
    """Reject invalid persisted scores on both record types for a 1/1 split."""
    with pytest.raises(ValueError, match=_SCORE):
        type(record).from_dict({**record.to_dict(), _SCORE: bad_score})


@pytest.mark.parametrize('saved_score', [0, 1])
@SVCs('invariant-clarification:SVC_CORE_0005')
def test_question_requires_opposing_verdicts(saved_score: int) -> None:
    """Neither construction nor restoration accepts one-sided verdicts."""
    with pytest.raises(ValueError, match=_SCORE):
        DistinguishingQuestion(_QUESTION_ID, _OBSERVATION, (_POSITIVE,), saved_score)

    with pytest.raises(ValueError, match=_SCORE):
        DistinguishingQuestion.from_dict(
            {
                **cast(JsonObject, json.loads(_LEGACY_QUESTION)),
                'evaluations': [_POSITIVE.to_dict()],
                _SCORE: saved_score,
            },
        )


@pytest.mark.parametrize('bad_score', [True, 1.0, 1.5, 0, -1, 2])
def test_question_rejects_invalid_score(bad_score: JsonValue) -> None:
    """Reject bool, float, or a score other than the actual positive split."""
    with pytest.raises(ValueError, match=_SCORE):
        DistinguishingQuestion(_QUESTION_ID, _OBSERVATION, _SPLIT, cast(int, bad_score))


@pytest.mark.parametrize('bad_score', [False, float(0), 0.5, -1, 1])
@SVCs('invariant-clarification:SVC_CORE_0005')
def test_observation_rejects_wrong_zero_score(bad_score: JsonValue) -> None:
    """Even a zero split requires the correct integer at each boundary."""
    with pytest.raises(ValueError, match=_SCORE):
        EvaluatedObservation(_OBSERVATION, (_POSITIVE,), cast(int, bad_score))

    snapshot = EvaluatedObservation(_OBSERVATION, (_POSITIVE,), score=0).to_dict()
    with pytest.raises(ValueError, match=_SCORE):
        EvaluatedObservation.from_dict({**snapshot, _SCORE: bad_score})


@SVCs(
    'invariant-clarification:SVC_CORE_0002',
    'invariant-clarification:SVC_CORE_0005',
    'invariant-clarification:SVC_CORE_APP_0002.2',
)
@settings(max_examples=_MAX_EXAMPLES, derandomize=True)
@given(st.lists(st.sampled_from(tuple(Verdict)), max_size=_MAX_VERDICTS))
@example(list(_MIXED_VERDICTS))
@example([])
def test_scoring_matches_independent_oracle(verdicts: list[Verdict]) -> None:
    """Only keep the paired P/F portion after removing the unbalanced tail."""
    expected = _expected_pairs(verdicts)
    record = EvaluatedObservation(
        _OBSERVATION,
        tuple(
            Evaluation(f'C{index}', verdict) for index, verdict in enumerate(verdicts)
        ),
        expected,
    )
    assert EvaluatedObservation.from_dict(record.to_dict()) == record

    question = select_from_evaluated((record,))
    if expected:
        assert question is not None
        assert question.score == expected
    else:
        assert question is None

    with pytest.raises(ValueError, match=_SCORE):
        EvaluatedObservation.from_dict({**record.to_dict(), _SCORE: expected + 1})
