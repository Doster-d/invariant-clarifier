"""Exercise native CEL reuse, isolation, and failures at the evaluator boundary."""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from weakref import ReferenceType, ref

import pytest
from cel_expr_python import cel
from reqstool_python_decorators.decorators.decorators import SVCs

from invariant_clarification import (
    Observation,
    OracleCandidate,
    Verdict,
    evaluate_candidate,
)
from invariant_clarification.demo import duplicate_removal_session
from invariant_clarification.oracle import _cel, evaluator
from invariant_clarification.session.selection import evaluate_observations

type _CompileLog = list[tuple[str, ReferenceType[cel.Expression]]]
_RESULT_NAME = 'result'
_TRUE_EXPRESSION = 'true'
_ENVIRONMENT = '_environment'
_CACHE_CAPACITY = 256


def _candidate(predicate: str) -> OracleCandidate:
    return OracleCandidate(
        candidate_id='C1',
        interpretation='candidate',
        property_revision=1,
        scope='test',
        required_data=(_RESULT_NAME,),
        applicability_expression=_TRUE_EXPRESSION,
        sufficiency_expression=_TRUE_EXPRESSION,
        predicate_expression=predicate,
    )


@pytest.fixture
def native_compiles(monkeypatch: pytest.MonkeyPatch) -> Iterator[_CompileLog]:
    """Measure actual native compiles in a fresh evaluator environment."""
    environment = _cel._environment.__wrapped__()  # noqa: SLF001
    monkeypatch.setattr(_cel, _ENVIRONMENT, lambda: environment)
    original = cel.Env.compile
    compiled: _CompileLog = []

    def observe_compile(  # noqa: WPS430
        env: cel.Env, expression: str, *, disable_check: bool = False
    ) -> cel.Expression:
        program = original(env, expression, disable_check=disable_check)
        compiled.append((expression, ref(program)))
        return program

    monkeypatch.setattr(cel.Env, 'compile', observe_compile)
    yield compiled
    _cel._compile_checked.cache_clear()  # noqa: SLF001


def test_control_scenario_compiles_three_times(
    native_compiles: _CompileLog,
) -> None:
    """Compile the original 100-observation workload at most three times."""
    session, question = duplicate_removal_session()

    evaluated = evaluate_observations(session.candidates, (question.observation,) * 100)

    assert all(entry.evaluations == question.evaluations for entry in evaluated)
    assert [expression for expression, _ in native_compiles] == [
        _TRUE_EXPRESSION,
        'result == [1, 2, 3]',
        'result == [1, 3]',
    ]


@SVCs('invariant-clarification:SVC_CORE_0001')
def test_shared_program_isolates_observations(
    native_compiles: _CompileLog,
) -> None:
    """Share a cold program without sharing its input or runtime errors."""
    candidate = _candidate('result.item == 1')
    observations = (
        Observation.from_value({_RESULT_NAME: {'item': 1}}),
        Observation.from_value({_RESULT_NAME: {'item': 0}}),
        Observation.from_value({_RESULT_NAME: {}}),
    ) * 2
    ready = Barrier(len(observations), timeout=5)

    def verdict(observation: Observation) -> Verdict:  # noqa: WPS430
        ready.wait()
        return evaluate_candidate(candidate, observation).verdict

    with ThreadPoolExecutor(max_workers=len(observations)) as executor:
        assert (
            tuple(executor.map(verdict, observations))
            == (
                Verdict.P,
                Verdict.F,
                Verdict.ERROR,
            )
            * 2
        )

    assert [expression for expression, _ in native_compiles] == [
        _TRUE_EXPRESSION,
        'result.item == 1',
    ]


@SVCs('invariant-clarification:SVC_CORE_0001')
def test_revised_expression_compiles_separately(
    native_compiles: _CompileLog,
) -> None:
    """Changing an expression under the same ID changes its compiled program."""
    observation = Observation.from_value({_RESULT_NAME: 2})
    original = _candidate('result == 2')
    revised = _candidate('result == 1')

    assert evaluator.validate_candidate_expressions(original) == ()
    assert evaluate_candidate(original, observation).verdict is Verdict.P
    assert evaluate_candidate(revised, observation).verdict is Verdict.F
    assert evaluate_candidate(original, observation).verdict is Verdict.P
    assert [expression for expression, _ in native_compiles] == [
        _TRUE_EXPRESSION,
        'result == 2',
        'result == 1',
    ]


def test_program_stays_in_its_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A cached boolean program cannot bypass checking in another environment."""
    boolean_env = cel.NewEnv(variables={_RESULT_NAME: cel.Type.BOOL})
    numeric_env = cel.NewEnv(variables={_RESULT_NAME: cel.Type.INT})
    candidate = _candidate(_RESULT_NAME)
    observation = Observation.from_value({_RESULT_NAME: True})

    monkeypatch.setattr(_cel, _ENVIRONMENT, lambda: boolean_env)
    assert evaluate_candidate(candidate, observation).verdict is Verdict.P

    monkeypatch.setattr(_cel, _ENVIRONMENT, lambda: numeric_env)
    rejected = evaluate_candidate(candidate, observation)
    assert rejected.verdict is Verdict.ERROR
    assert rejected.diagnostics == ('predicate: BOOL required',)


def test_eviction_releases_oldest_program(
    native_compiles: _CompileLog,
) -> None:
    """Bound retained native programs without dropping the most recently used."""
    observation = Observation.from_value({_RESULT_NAME: 0})
    for bound in range(_CACHE_CAPACITY):
        evaluate_candidate(_candidate(f'result > {bound}'), observation)
    oldest = native_compiles[1][1]
    latest = native_compiles[-1][1]

    assert oldest() is None
    assert latest() is not None
    assert (
        evaluate_candidate(_candidate('result > 0'), observation).verdict is Verdict.F
    )
    assert native_compiles[-1][0] == 'result > 0'
