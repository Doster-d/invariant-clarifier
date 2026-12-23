"""Verify deterministic evaluation of oracle candidates."""

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs

from invariant_clarification import (
    Observation,
    OracleCandidate,
    Verdict,
    evaluate_candidate,
)
from invariant_clarification.oracle.evaluator import validate_candidate_expressions

_RESULT_KEY = 'result'
_CEL_TRUE = 'true'
_MATCHING_PREDICATE = 'result == [1, 2, 3]'
_OBSERVATION = Observation.from_value({_RESULT_KEY: [1, 2, 3]})


def _candidate(
    predicate: str,
    *,
    applicability: str = _CEL_TRUE,
    sufficiency: str = _CEL_TRUE,
) -> OracleCandidate:
    """Build a candidate for one evaluation test."""
    return OracleCandidate(
        candidate_id='C1',
        interpretation='candidate rule',
        property_revision=1,
        scope='test',
        required_data=(_RESULT_KEY,),
        applicability_expression=applicability,
        sufficiency_expression=sufficiency,
        predicate_expression=predicate,
    )


@pytest.mark.parametrize(
    ('candidate', 'stages'),
    [
        (
            _candidate('result > 0', applicability='false', sufficiency='1'),
            ('sufficiency',),
        ),
        (_candidate('result > 0'), ()),
    ],
)
def test_validation_requires_boolean_expressions(
    candidate: OracleCandidate,
    stages: tuple[str, ...],
) -> None:
    """Accept comparisons but report a numeric stage even if it would not run."""
    diagnostics = validate_candidate_expressions(candidate)

    assert tuple(message.partition(':')[0] for message in diagnostics) == stages


@SVCs(
    'invariant-clarification:SVC_CORE_0001',
    'invariant-clarification:SVC_CORE_APP_0002.1',
)
@pytest.mark.parametrize(
    ('candidate', 'observation', 'outcome'),
    [
        (_candidate(_MATCHING_PREDICATE), _OBSERVATION, (Verdict.P, True, True)),
        (_candidate('result == [1, 3]'), _OBSERVATION, (Verdict.F, True, True)),
        (
            _candidate(_MATCHING_PREDICATE, sufficiency='sufficient == true'),
            Observation.from_value({_RESULT_KEY: [1, 2, 3], 'sufficient': False}),
            (Verdict.U, True, False),
        ),
        (
            _candidate(_MATCHING_PREDICATE, applicability='applicable == true'),
            Observation.from_value({_RESULT_KEY: [1, 2, 3], 'applicable': False}),
            (Verdict.NA, False, None),
        ),
        (
            _candidate('exception == "ValueError"'),
            Observation.from_value({'exception': 'ValueError'}),
            (Verdict.P, True, True),
        ),
    ],
    ids=(
        'return-pass',
        'return-fail',
        'return-unknown',
        'return-na',
        'expected-exception',
    ),
)
def test_completed_verdicts(
    candidate: OracleCandidate,
    observation: Observation,
    outcome: tuple[Verdict, bool, bool | None],
) -> None:
    """Keep terminal stage flags distinct, including an observed target exception."""
    evaluation = evaluate_candidate(candidate, observation)

    assert evaluation.candidate_id == candidate.candidate_id
    assert (evaluation.verdict, evaluation.applicable, evaluation.sufficient) == outcome
    assert evaluation.diagnostics == ()


@pytest.mark.parametrize(
    ('candidate', 'stage', 'completed'),
    [
        (
            _candidate(_CEL_TRUE, applicability='result =='),
            'applicability',
            (None, None),
        ),
        (_candidate(_CEL_TRUE, sufficiency='result =='), 'sufficiency', (True, None)),
        (_candidate('result =='), 'predicate', (True, True)),
    ],
)
@SVCs('invariant-clarification:SVC_CORE_0001')
def test_compile_error(
    candidate: OracleCandidate,
    stage: str,
    completed: tuple[bool | None, bool | None],
) -> None:
    """Preserve completed stages and identify the stage that failed to compile."""
    evaluation = evaluate_candidate(candidate, _OBSERVATION)

    assert evaluation.verdict is Verdict.ERROR
    assert (evaluation.applicable, evaluation.sufficient) == completed
    assert evaluation.diagnostics[0].startswith(f'{stage}:')


@pytest.mark.parametrize('expression', ['result + 1', 'result.missing'])
@SVCs('invariant-clarification:SVC_CORE_0001')
def test_runtime_error(expression: str) -> None:
    """Report runtime failures without converting them to U or NA."""
    evaluation = evaluate_candidate(_candidate(expression), _OBSERVATION)

    assert evaluation.verdict is Verdict.ERROR
    assert evaluation.applicable is True
    assert evaluation.sufficient is True
    assert evaluation.diagnostics
