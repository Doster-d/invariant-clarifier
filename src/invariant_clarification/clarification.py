"""Select distinguishing observations and apply developer decisions."""

from collections.abc import Mapping
from enum import StrEnum


class Outcome(StrEnum):
    """Semantic verdicts and separate non-semantic evaluation outcomes."""

    PASS = 'P'
    FAIL = 'F'
    UNKNOWN = 'U'
    NOT_APPLICABLE = 'NA'
    ERROR = 'ERROR'


class Answer(StrEnum):
    """Developer judgment about the admissibility of one observation."""

    ACCEPT = 'accept'
    REJECT = 'reject'
    DEFER = 'defer'


class InconsistentMatrixError(ValueError):
    """Observations have different sets of active candidates."""


def _score(judgments: Mapping[str, Outcome]) -> int:
    outcomes = tuple(judgments.values())
    return min(outcomes.count(Outcome.PASS), outcomes.count(Outcome.FAIL))


def select_witness(matrix: Mapping[str, Mapping[str, Outcome]]) -> str | None:
    """Select a distinguishing observation from a finite search domain.

    All rows must describe the same candidate set. The caller orders
    observations by preference (for example, by increasing complexity).
    Return None if no row has both a pass and a fail.
    """
    if len({frozenset(judgments) for judgments in matrix.values()}) > 1:
        raise InconsistentMatrixError
    chosen: str | None = None
    best_score = 0
    for observation_id, judgments in matrix.items():
        score = _score(judgments)
        if score > best_score:
            chosen = observation_id
            best_score = score
    return chosen


def retain_candidates(
    judgments: Mapping[str, Outcome],
    answer: Answer,
) -> tuple[str, ...]:
    """Retain candidates that are not contradicted by the answer.

    This is not approval of any remaining candidate as a general property.
    Unknown, inapplicable and erroneous evaluations do not eliminate one.
    """
    if answer is Answer.DEFER:
        return tuple(judgments)
    opposite = {
        Answer.ACCEPT: Outcome.FAIL,
        Answer.REJECT: Outcome.PASS,
    }[answer]
    return tuple(
        candidate_id
        for candidate_id, outcome in judgments.items()
        if outcome != opposite
    )
