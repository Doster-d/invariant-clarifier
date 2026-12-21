"""Verify deterministic evaluation of oracle candidates."""

# flake8: noqa: WPS202
import pytest
from reqstool_python_decorators.decorators.decorators import SVCs

from invariant_clarification import (
    Observation,
    OracleCandidate,
    Verdict,
    evaluate_candidate,
)
from invariant_clarification.oracle.evaluator import validate_candidate_expressions


def test_validation_rejects_non_boolean_branch() -> None:
    """Reject a numeric expression during independent CEL validation."""
    diagnostics = validate_candidate_expressions(
        _candidate('result > 0', applicability='false', sufficiency='1'),
    )

    assert any(message.startswith('sufficiency:') for message in diagnostics)


def test_validation_accepts_numeric_comparison() -> None:
    """Accept comparisons because CEL reports their boolean return type."""
    diagnostics = validate_candidate_expressions(
        _candidate('result > 0'),
    )

    assert diagnostics == ()


result_key = 'result'


def _candidate(
    predicate: str,
    *,
    applicability: str = 'true',
    sufficiency: str = 'true',
) -> OracleCandidate:
    """Build a candidate for one evaluation test."""
    return OracleCandidate(
        candidate_id='C1',
        interpretation='candidate',
        property_revision=1,
        scope='test',
        required_data=(result_key,),
        applicability_expression=applicability,
        sufficiency_expression=sufficiency,
        predicate_expression=predicate,
    )


@SVCs('invariant-clarification:SVC_CORE_0001')  # noqa: WPS226
def test_boolean_verdicts() -> None:
    """Return semantic outcomes for true and false candidate predicates."""
    observation = Observation.from_value({result_key: [1, 2, 3]})

    passing = evaluate_candidate(_candidate('result == [1, 2, 3]'), observation)
    failing = evaluate_candidate(_candidate('result == [1, 3]'), observation)

    assert passing.verdict is Verdict.P
    assert failing.verdict is Verdict.F


@SVCs('invariant-clarification:SVC_CORE_0001')  # noqa: WPS226
def test_insufficient_data() -> None:
    """Keep insufficient data separate from a failed property."""
    evaluation = evaluate_candidate(
        _candidate('result == [1, 2, 3]', sufficiency='sufficient == true'),
        Observation.from_value({result_key: [1, 2, 3], 'sufficient': False}),
    )

    assert evaluation.verdict is Verdict.U
    assert evaluation.sufficient is False


@SVCs('invariant-clarification:SVC_CORE_0001')  # noqa: WPS226
def test_not_applicable() -> None:
    """Keep a non-applicable observation separate from insufficient data."""
    evaluation = evaluate_candidate(
        _candidate('result == [1, 2, 3]', applicability='applicable == true'),
        Observation.from_value({result_key: [1, 2, 3], 'applicable': False}),
    )

    assert evaluation.verdict is Verdict.NA
    assert evaluation.applicable is False


@SVCs('invariant-clarification:SVC_CORE_0001')  # noqa: WPS226
def test_expected_exception() -> None:
    """Treat an expected target exception as an observable result."""
    evaluation = evaluate_candidate(
        _candidate('exception == "ValueError"'),
        Observation.from_value({'exception': 'ValueError'}),
    )

    assert evaluation.verdict is Verdict.P


@pytest.mark.parametrize(
    ('candidate', 'stage', 'completed'),
    [
        (_candidate('true', applicability='result =='), 'applicability', (None, None)),
        (_candidate('true', sufficiency='result =='), 'sufficiency', (True, None)),
        (_candidate('result =='), 'predicate', (True, True)),
    ],
)
@SVCs('invariant-clarification:SVC_CORE_0001')  # noqa: WPS226
def test_compile_error(
    candidate: OracleCandidate,
    stage: str,
    completed: tuple[bool | None, bool | None],
) -> None:
    """Preserve completed stages and identify the stage that failed to compile."""
    evaluation = evaluate_candidate(
        candidate,
        Observation.from_value({result_key: [1, 2, 3]}),
    )

    assert evaluation.verdict is Verdict.ERROR
    assert (evaluation.applicable, evaluation.sufficient) == completed
    assert evaluation.diagnostics[0].startswith(f'{stage}:')


@pytest.mark.parametrize('expression', ['result + 1', 'result.missing'])
@SVCs('invariant-clarification:SVC_CORE_0001')  # noqa: WPS226
def test_runtime_error(expression: str) -> None:
    """Report runtime failures without converting them to U or NA."""
    evaluation = evaluate_candidate(
        _candidate(expression),
        Observation.from_value({result_key: [1, 2, 3]}),
    )

    assert evaluation.verdict is Verdict.ERROR
    assert evaluation.applicable is True
    assert evaluation.sufficient is True
    assert evaluation.diagnostics
