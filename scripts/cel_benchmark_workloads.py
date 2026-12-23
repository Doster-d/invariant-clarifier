"""Build deterministic candidate and observation batches for the CEL benchmark."""

from collections.abc import Iterator
from dataclasses import replace
from itertools import product

from invariant_clarification import Observation, OracleCandidate
from invariant_clarification.demo import duplicate_removal_session

type Workload = tuple[tuple[OracleCandidate, ...], tuple[Observation, ...]]

_CANDIDATE_COUNTS = (2, 10, 100)
_OBSERVATION_COUNTS = (10, 100)
_CONTROL = 'control'
_DISTINCT = 'distinct'
_REPEATED = 'repeated'


def cases() -> Iterator[tuple[int, int, str]]:
    """Yield the synthetic matrix and the unchanged demo control."""
    yield from product(_CANDIDATE_COUNTS, _OBSERVATION_COUNTS, (_REPEATED, _DISTINCT))
    yield 2, 100, _CONTROL


def _candidate(
    template: OracleCandidate, index: int, *, distinct: bool
) -> OracleCandidate:
    candidate_number = index + 1
    expected = index % 2
    return replace(
        template,
        candidate_id=f'C{candidate_number}',
        applicability_expression=f'{index} >= 0' if distinct else 'true',
        sufficiency_expression=f'{index} <= {index}' if distinct else 'true',
        predicate_expression=(
            f'result == {expected} && {index} == {index}'
            if distinct
            else f'result == {expected}'
        ),
    )


def build_workload(
    candidate_count: int, observation_count: int, shape: str
) -> Workload:
    """Build a batch with the given size and expression-sharing pattern."""
    control, question = duplicate_removal_session()
    if shape == _CONTROL:
        return control.candidates, (question.observation,) * observation_count
    candidates = tuple(
        _candidate(control.candidates[index % 2], index, distinct=shape == _DISTINCT)
        for index in range(candidate_count)
    )
    observations = tuple(
        Observation.from_value({'result': index % 2})
        for index in range(observation_count)
    )
    return candidates, observations


def mixed_workload() -> Workload:
    """Build the correctness check for mixed verdicts and CEL diagnostics."""
    candidates, _ = build_workload(2, 0, _REPEATED)
    mixed_candidates = (
        replace(
            candidates[0],
            applicability_expression='applicable == true',
            sufficiency_expression='sufficient',
        ),
        candidates[1],
        replace(candidates[0], candidate_id='C3', predicate_expression='result =='),
        replace(
            candidates[0], candidate_id='C4', predicate_expression='result.item == 1'
        ),
        replace(candidates[0], candidate_id='C5', predicate_expression='1'),
    )
    return mixed_candidates, tuple(
        Observation.from_value(
            {'applicable': applicable, 'sufficient': enough, 'result': 1}
        )
        for applicable, enough in product((False, True), repeat=2)
    )
