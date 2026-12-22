"""Compare a baseline evaluator file against the installed project's evaluator.

From the repository root, with the project environment already installed:

    baseline_ref=14f3417eca5445a0ea0b96b2e3e047fdd8d371c0
    evaluator_path=src/invariant_clarification/oracle/evaluator.py
    git show "$baseline_ref:$evaluator_path" > /tmp/cel_baseline.py
    .venv/bin/python scripts/benchmark_cel.py /tmp/cel_baseline.py

The only swapped implementation is the evaluator called by selection. Timings
cover evaluation of a batch, excluding workload construction, cache setup,
serialization, and compile-count instrumentation. Both modes have a warmed
native compiler. A cold sample starts with no cached expressions; a warm
sample runs immediately after the same batch. This does not imply cache hits
if the batch's expressions exceed the cache capacity.
"""

import argparse
import json
import platform
import sys
from importlib import util
from importlib.metadata import version
from pathlib import Path
from types import ModuleType

from cel_benchmark_measurements import compare
from cel_benchmark_workloads import build_workload, cases, mixed_workload


def _load_baseline(path: Path) -> ModuleType:
    spec = util.spec_from_file_location('cel_benchmark_baseline', path)
    if spec is None or spec.loader is None:
        msg = f'Cannot load evaluator source from {path}'
        raise ValueError(msg)
    baseline = util.module_from_spec(spec)
    spec.loader.exec_module(baseline)
    return baseline


def _reports(baseline: ModuleType, repeats: int) -> list[dict[str, object]]:
    reports = []
    for candidates, observations, shape in cases():
        workload = build_workload(candidates, observations, shape)
        reports.extend(
            {
                'candidates': candidates,
                'observations': observations,
                'expressions': shape,
                'cache': 'warm' if warm else 'cold',
                **compare(baseline, workload, repeats, warm=warm),
            }
            for warm in (False, True)
        )
    return reports


def main() -> None:
    """Print per-batch samples, medians, compile counts, and equality results."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline', type=Path)
    parser.add_argument('--repeats', type=int, default=5)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error('--repeats must be positive')
    baseline = _load_baseline(args.baseline)
    compare(baseline, mixed_workload(), 1, warm=False)
    sys.stdout.write(
        json.dumps(
            {
                'command': [sys.executable, *sys.argv],
                'platform': platform.platform(),
                'python': platform.python_version(),
                'cel_expr_python': version('cel-expr-python'),
                'repeats': args.repeats,
                'mixed_verdicts_and_diagnostics_equal': True,
                'results': _reports(baseline, args.repeats),
            },
            indent=2,
        )
        + '\n'
    )


if __name__ == '__main__':
    main()
