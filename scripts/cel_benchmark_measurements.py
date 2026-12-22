"""Measure evaluation and verify serialized results independently of timing."""

import json
from functools import partialmethod
from itertools import count
from statistics import median
from time import perf_counter_ns
from types import ModuleType
from unittest.mock import patch

from cel_benchmark_workloads import Workload
from cel_expr_python import cel

from invariant_clarification.oracle import _cel, evaluator
from invariant_clarification.session import selection

_NATIVE_COMPILE = cel.Env.compile


def _reset_cache(implementation: ModuleType) -> None:
    if implementation is evaluator:
        _cel._compile_checked.cache_clear()  # noqa: SLF001


def _observe_compile(
    environment: cel.Env,
    expression: str,
    *,
    tally: count,
    disable_check: bool = False,
) -> cel.Expression:
    next(tally)
    return _NATIVE_COMPILE(environment, expression, disable_check=disable_check)


def _compile_count(workload: Workload) -> tuple[int, str]:
    tally = count()
    observe = partialmethod(_observe_compile, tally=tally)
    with patch.object(cel.Env, 'compile', observe):
        evaluated = selection.evaluate_observations(*workload)
    question = selection.select_from_evaluated(evaluated)
    return next(tally), json.dumps(
        {
            'evaluations': [observation.to_dict() for observation in evaluated],
            'question': None if question is None else question.to_dict(),
        },
        sort_keys=True,
    )


def _measure(
    implementation: ModuleType, workload: Workload, repeats: int, *, warm: bool
) -> tuple[dict[str, object], str]:
    samples = []
    with patch.object(
        selection, 'evaluate_candidate', implementation.evaluate_candidate
    ):
        _reset_cache(implementation)
        selection.evaluate_observations(*workload)
        for _ in range(repeats):
            if not warm:
                _reset_cache(implementation)
            start = perf_counter_ns()
            selection.evaluate_observations(*workload)
            samples.append(perf_counter_ns() - start)
        if not warm:
            _reset_cache(implementation)
        compiles, serialized = _compile_count(workload)
    return {
        'samples_ns': samples,
        'median_ns': median(samples),
        'native_compiles': compiles,
    }, serialized


def compare(
    baseline: ModuleType, workload: Workload, repeats: int, *, warm: bool
) -> dict[str, object]:
    """Measure both evaluators and require identical batch and question output."""
    before, before_wire = _measure(baseline, workload, repeats, warm=warm)
    after, after_wire = _measure(evaluator, workload, repeats, warm=warm)
    if before_wire != after_wire:
        msg = 'Baseline and current evaluator produced different serialized output'
        raise RuntimeError(msg)
    return {'baseline': before, 'current': after, 'outputs_equal': True}
