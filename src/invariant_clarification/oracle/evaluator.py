"""Evaluate candidate oracles through the supported CEL boundary."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from cel_expr_python import cel
from reqstool_python_decorators.decorators.decorators import Requirements

from invariant_clarification.domain.enums import Verdict
from invariant_clarification.domain.evaluation import Evaluation
from invariant_clarification.models import Observation, OracleCandidate

_VARIABLES = MappingProxyType(
    {
        'input': cel.Type.DYN,
        'result': cel.Type.DYN,
        'exception': cel.Type.DYN,
        'applicable': cel.Type.DYN,
        'sufficient': cel.Type.DYN,
    }
)
_ENV = cel.NewEnv(variables=_VARIABLES)


def _evaluate(expression: str, observation: Mapping[str, object]) -> object:
    compiled = _ENV.compile(expression)
    return compiled.eval(data=observation).plain_value()


def _evaluate_boolean(
    expression: str,
    observation: Mapping[str, object],
    label: str,
) -> tuple[bool | None, str | None]:
    try:
        candidate_value = _evaluate(expression, observation)
    except Exception as error:
        return None, f'{label}: {error}'
    if not isinstance(candidate_value, bool):
        return None, f'{label} must return a boolean'
    return candidate_value, None


def _error(candidate_id: str, message: str) -> Evaluation:
    return Evaluation(
        candidate_id=candidate_id,
        verdict=Verdict.ERROR,
        diagnostics=(message,),
    )


def _outcome(  # noqa: WPS212
    candidate: OracleCandidate,
    observation: Observation,
) -> Evaluation:
    observation_data = observation.to_dict()
    applicable, error = _evaluate_boolean(
        candidate.applicability_expression,
        observation_data,
        'applicability',
    )
    if error is not None:
        return _error(candidate.candidate_id, error)
    if applicable is False:
        return Evaluation(
            candidate_id=candidate.candidate_id,
            verdict=Verdict.NA,
            applicable=False,
        )
    sufficient, error = _evaluate_boolean(
        candidate.sufficiency_expression,
        observation_data,
        'sufficiency',
    )
    if error is not None:
        return _error(candidate.candidate_id, error)
    if sufficient is False:
        return Evaluation(
            candidate_id=candidate.candidate_id,
            verdict=Verdict.U,
            applicable=True,
            sufficient=False,
        )
    predicate, error = _evaluate_boolean(
        candidate.predicate_expression,
        observation_data,
        'predicate',
    )
    if error is not None:
        return _error(candidate.candidate_id, error)
    return Evaluation(
        candidate_id=candidate.candidate_id,
        verdict=Verdict.P if predicate else Verdict.F,
        applicable=True,
        sufficient=True,
    )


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
    diagnostic message.

    Args:
        candidate: Candidate expressions to evaluate.
        observation: JSON-compatible observation supplied to those expressions.

    Returns:
        The candidate evaluation and any applicable diagnostics.
    """
    return _outcome(candidate, observation)
