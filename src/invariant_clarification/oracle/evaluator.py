"""Evaluate candidate oracles through the supported CEL boundary."""

from __future__ import annotations

from collections.abc import Mapping
from functools import cache
from typing import Any

from cel_expr_python import cel
from reqstool_python_decorators.decorators.decorators import Requirements

from invariant_clarification.domain import observation as observation_model
from invariant_clarification.domain.candidates import OracleCandidate
from invariant_clarification.domain.enums import Verdict
from invariant_clarification.domain.errors import fail
from invariant_clarification.domain.evaluation import Evaluation
from invariant_clarification.domain.observation import (
    CEL_DYNAMIC_FIELDS,
    CEL_SUFFICIENCY_FIELD,
    Observation,
)

SUPPORTED_VARIABLES = observation_model.SUPPORTED_VARIABLES


@cache
def _environment() -> cel.Env:
    variables = dict.fromkeys(CEL_DYNAMIC_FIELDS, cel.Type.DYN)
    variables[CEL_SUFFICIENCY_FIELD] = cel.Type.BOOL
    return cel.NewEnv(variables=variables)


def _compile_boolean(expression: str) -> Any:
    compiled = _environment().compile(expression)
    if compiled.return_type() != cel.Type.BOOL:
        fail(TypeError, 'BOOL required')
    return compiled


def _evaluate_boolean(
    expression: str,
    observation: Mapping[str, object],
    label: str,
) -> bool | str:
    try:
        candidate_value = (
            _compile_boolean(expression).eval(data=observation).plain_value()
        )
    except Exception as error:
        return f'{label}: {error}'
    if not isinstance(candidate_value, bool):
        return f'{label} must return a boolean'
    return candidate_value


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
            _compile_boolean(expression)
        except Exception as error:
            diagnostics.append(f'{label}: {error}')
    return tuple(diagnostics)


@Requirements('invariant-clarification:CORE_0001')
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
    applicable = _evaluate_boolean(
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
    sufficient = _evaluate_boolean(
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
    predicate = _evaluate_boolean(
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
