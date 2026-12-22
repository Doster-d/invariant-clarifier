"""Verify oracle outcomes and canonical observation ordering."""

from dataclasses import replace

import pytest
from tests.unit.fixtures import make_candidates

from invariant_clarification.demo import duplicate_removal_session
from invariant_clarification.domain.enums import Verdict
from invariant_clarification.domain.evaluation import CommonOracleResult, Evaluation
from invariant_clarification.domain.observation import Observation
from invariant_clarification.oracle.evaluator import (
    evaluate_candidate,
    validate_candidate_expressions,
)
from invariant_clarification.session.selection import complexity_key

_APPLICABILITY = 'applicability'
_SUFFICIENCY = 'sufficiency'
_PREDICATE = 'predicate'
_TRUE_EXPRESSION = 'true'
_FALSE_EXPRESSION = 'false'
_NON_BOOLEAN = '1'
_RESULT_KEY = 'result'
_INPUT = 'input'
_REVISION_ID = 'id'


@pytest.mark.parametrize(
    ('stage', 'completed'),
    [
        (_APPLICABILITY, (None, None)),
        (_SUFFICIENCY, (True, None)),
        (_PREDICATE, (True, True)),
    ],
)
def test_non_boolean_stage_reports_error(
    stage: str,
    completed: tuple[bool | None, bool | None],
) -> None:
    """Keep the candidate ID and completed stages when a stage fails."""
    session, question = duplicate_removal_session()
    candidate = replace(session.candidates[0], **{f'{stage}_expression': _NON_BOOLEAN})

    evaluation = evaluate_candidate(candidate, question.observation)

    assert evaluation.candidate_id == candidate.candidate_id
    assert evaluation.verdict is Verdict.ERROR
    assert (evaluation.applicable, evaluation.sufficient) == completed
    assert evaluation.diagnostics[0].startswith(f'{stage}:')


@pytest.mark.parametrize(
    ('stage', 'expression', 'verdict', 'completed'),
    [
        (_APPLICABILITY, _FALSE_EXPRESSION, Verdict.NA, (False, None)),
        (_SUFFICIENCY, _FALSE_EXPRESSION, Verdict.U, (True, False)),
        (_PREDICATE, _TRUE_EXPRESSION, Verdict.P, (True, True)),
        (_PREDICATE, _FALSE_EXPRESSION, Verdict.F, (True, True)),
    ],
    ids=['not-applicable', 'insufficient', 'pass', 'fail'],
)
def test_evaluation_records_completed_stages(
    stage: str,
    expression: str,
    verdict: Verdict,
    completed: tuple[bool | None, bool | None],
) -> None:
    """Record the outcome and flags without adding error diagnostics."""
    session, question = duplicate_removal_session()
    candidate = replace(session.candidates[0], **{f'{stage}_expression': expression})

    evaluation = evaluate_candidate(candidate, question.observation)

    assert evaluation.candidate_id == candidate.candidate_id
    assert evaluation.verdict is verdict
    assert (evaluation.applicable, evaluation.sufficient) == completed
    assert evaluation.diagnostics == ()


def test_applicability_validation_requires_bool() -> None:
    """Diagnose the applicability expression even without an observation."""
    candidate = replace(make_candidates()[0], applicability_expression=_NON_BOOLEAN)

    assert validate_candidate_expressions(candidate) == (
        'applicability: BOOL required',
    )


def test_complexity_key_uses_canonical_json() -> None:
    """Base the selection tie-break on compact JSON with sorted object keys."""
    first = Observation.from_value({_RESULT_KEY: [1, 2], _INPUT: [2, 1]})
    second = Observation.from_value({_INPUT: [2, 1], _RESULT_KEY: [1, 2]})
    canonical = '{"input":[2,1],"result":[1,2]}'

    assert complexity_key(first) == complexity_key(second)
    assert complexity_key(first) == (len(canonical), canonical)


def test_evaluation_diagnostics_round_trip() -> None:
    """Restore recorded diagnostics and default an omitted legacy field."""
    diagnostics = ('predicate: broken',)
    evaluation = Evaluation('C1', Verdict.ERROR, diagnostics)
    snapshot = dict(evaluation.to_dict())

    assert Evaluation.from_dict(snapshot).diagnostics == diagnostics

    snapshot.pop('diagnostics')
    assert Evaluation.from_dict(snapshot).diagnostics == ()


def test_common_result_copies_nested_json() -> None:
    """Keep serialized schema and metadata independent of caller mutations."""
    observed_values = [1, 2]
    revision = {_REVISION_ID: 1}
    common_result = CommonOracleResult(
        observation_schema={_RESULT_KEY: observed_values},
        cel_oracle=_TRUE_EXPRESSION,
        applicability=_TRUE_EXPRESSION,
        data_sufficiency=_TRUE_EXPRESSION,
        pytest_wrapper='check.py',
        run_metadata={'revision': revision},
    )
    snapshot = common_result.to_dict()
    assert snapshot['observation_schema'] == {_RESULT_KEY: [1, 2]}
    assert snapshot['run_metadata'] == {'revision': {_REVISION_ID: 1}}

    observed_values.append(3)
    revision[_REVISION_ID] = 2

    snapshot = common_result.to_dict()
    assert snapshot['observation_schema'] == {_RESULT_KEY: [1, 2]}
    assert snapshot['run_metadata'] == {'revision': {_REVISION_ID: 1}}
