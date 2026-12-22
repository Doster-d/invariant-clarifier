"""Compile and execute checked boolean programs in the fixed CEL environment."""

from collections.abc import Mapping
from functools import cache, lru_cache
from threading import Lock

from cel_expr_python import cel

from invariant_clarification.domain.observation import (
    CEL_DYNAMIC_FIELDS,
    CEL_SUFFICIENCY_FIELD,
)

_CACHE_SIZE = 256
_BOOL_REQUIRED = 'BOOL required'
_compile_lock = Lock()


class ExpressionError(Exception):
    """A rejected CEL expression, not an evaluator programming failure."""


@cache
def _environment() -> cel.Env:
    variables: dict[str, cel.Type] = dict.fromkeys(CEL_DYNAMIC_FIELDS, cel.Type.DYN)
    variables[CEL_SUFFICIENCY_FIELD] = cel.Type.BOOL
    return cel.NewEnv(variables=variables)


@lru_cache(maxsize=_CACHE_SIZE)
def _compile_checked(environment: cel.Env, expression: str) -> cel.Expression:
    # 0.1.4 reports native compile status as RuntimeError and rejects
    # unencodable strings at the binding boundary with TypeError.
    try:
        compiled = environment.compile(expression)
    except (RuntimeError, TypeError) as error:
        raise ExpressionError(str(error)) from error
    if compiled.return_type() != cel.Type.BOOL:
        raise ExpressionError(_BOOL_REQUIRED)
    return compiled


def compile_boolean(expression: str) -> cel.Expression:
    """Reuse a checked program only for the same environment and expression."""
    # lru_cache alone allows duplicate in-flight misses while CEL releases the GIL.
    with _compile_lock:
        return _compile_checked(_environment(), expression)


def evaluate_boolean(
    expression: str,
    observation: Mapping[str, object],
    label: str,
) -> bool | str:
    """Return the stage result or the existing stage-specific diagnostic."""
    try:
        compiled = compile_boolean(expression)
    except ExpressionError as error:
        return f'{label}: {error}'
    try:
        # Each call creates a fresh activation and arena; the native expression
        # supports concurrent evaluation with independent activations.
        candidate_value = compiled.eval(data=observation).plain_value()
    except (RuntimeError, TypeError, UnicodeDecodeError) as error:
        return f'{label}: {error}'
    if not isinstance(candidate_value, bool):
        return f'{label} must return a boolean'
    return candidate_value
