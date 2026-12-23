"""Evaluate candidate oracles through the supported CEL boundary."""

from __future__ import annotations

from reqstool_python_decorators.decorators.decorators import Requirements

from invariant_clarification.domain import observation as observation_model
from invariant_clarification.domain.candidates import OracleCandidate
from invariant_clarification.domain.enums import Verdict
from invariant_clarification.domain.evaluation import Evaluation
from invariant_clarification.domain.observation import Observation
from invariant_clarification.oracle._cel import (
    ExpressionError,
    compile_boolean,
    evaluate_boolean,
)

SUPPORTED_VARIABLES = observation_model.SUPPORTED_VARIABLES


def _error(
    candidate_id: str,
    message: str,
    *,
    applicable: bool | None = None,
    sufficient: bool | None = None,
) -> Evaluation:
    return Evaluation(
        candidate_id=candidate_id,
        verdict=Verdict.ERROR,
        diagnostics=(message,),
        applicable=applicable,
        sufficient=sufficient,
    )


def validate_candidate_expressions(candidate: OracleCandidate) -> tuple[str, ...]:
    """Compile every candidate expression and return technical diagnostics.

    Args:
        candidate: Candidate whose three CEL expressions are checked.

    Returns:
        Diagnostics for syntax or non-boolean static return types.

    Raises:
        AttributeError: If ``candidate`` does not expose candidate expressions.
    """
    diagnostics: list[str] = []
    for label, expression in (
        ('applicability', candidate.applicability_expression),
        ('sufficiency', candidate.sufficiency_expression),
        ('predicate', candidate.predicate_expression),
    ):
        try:
            compile_boolean(expression)
        except ExpressionError as error:
            diagnostics.append(f'{label}: {error}')
    return tuple(diagnostics)


@Requirements(
    'invariant-clarification:CORE_0001',
    'invariant-clarification:CORE_APP_0002.1',
)
def evaluate_candidate(
    candidate: OracleCandidate,
    observation: Observation,
) -> Evaluation:
    """Evaluate one candidate through applicability, sufficiency, and predicate.

    Applicability is evaluated first. A false applicability result returns
    ``NA``. If the observation is applicable but insufficient, the result is
    ``U``. Otherwise, the predicate determines ``P`` or ``F``. Expression
    failures and non-boolean expression results return ``ERROR`` with a
    diagnostic message. Completed stages keep their boolean results.

    Args:
        candidate: Candidate expressions to evaluate.
        observation: JSON-compatible observation supplied to those expressions.

    Returns:
        The candidate evaluation and any applicable diagnostics.
    """
    observation_data = observation.to_dict()
    applicable = evaluate_boolean(
        candidate.applicability_expression,
        observation_data,
        'applicability',
    )
    if isinstance(applicable, str):
        return _error(candidate.candidate_id, applicable)
    if applicable is False:
        return Evaluation(
            candidate_id=candidate.candidate_id,
            verdict=Verdict.NA,
            applicable=False,
        )
    sufficient = evaluate_boolean(
        candidate.sufficiency_expression,
        observation_data,
        'sufficiency',
    )
    if isinstance(sufficient, str):
        return _error(candidate.candidate_id, sufficient, applicable=True)
    if sufficient is False:
        return Evaluation(
            candidate_id=candidate.candidate_id,
            verdict=Verdict.U,
            applicable=True,
            sufficient=False,
        )
    predicate = evaluate_boolean(
        candidate.predicate_expression,
        observation_data,
        'predicate',
    )
    if isinstance(predicate, str):
        evaluation = _error(
            candidate.candidate_id, predicate, applicable=True, sufficient=True
        )
    else:
        evaluation = Evaluation(
            candidate_id=candidate.candidate_id,
            verdict=Verdict.P if predicate else Verdict.F,
            applicable=True,
            sufficient=True,
        )
    return evaluation
