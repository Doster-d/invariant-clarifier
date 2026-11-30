"""Exercise the deterministic clarification algorithm on synthetic observations."""

import pytest

from invariant_clarification.clarification import (
    Answer,
    InconsistentMatrixError,
    Outcome,
    retain_candidates,
    select_witness,
)


def _row(*outcomes: Outcome) -> dict[str, Outcome]:
    return {str(index): outcome for index, outcome in enumerate(outcomes)}


def test_selects_most_balanced_witness() -> None:
    """Maximize the smaller group of definite and opposite judgments."""
    matrix = {
        'unbalanced': _row(Outcome.PASS, Outcome.FAIL, Outcome.FAIL, Outcome.FAIL),
        'balanced': _row(Outcome.PASS, Outcome.PASS, Outcome.FAIL, Outcome.FAIL),
    }

    assert select_witness(matrix) == 'balanced'


def test_preserves_order_on_equal_scores() -> None:
    """Prefer the first observation when scores tie."""
    matrix = {
        'simple': _row(Outcome.PASS, Outcome.FAIL),
        'complex': _row(Outcome.FAIL, Outcome.PASS),
    }

    assert select_witness(matrix) == 'simple'


def test_undefined_outcomes_do_not_distinguish() -> None:
    """Require both a pass and a fail on the same observation."""
    matrix = {
        'positive': _row(Outcome.PASS, Outcome.UNKNOWN, Outcome.ERROR),
        'negative': _row(Outcome.NOT_APPLICABLE, Outcome.FAIL, Outcome.UNKNOWN),
    }

    assert select_witness(matrix) is None


@pytest.mark.parametrize('matrix', [{}, {'empty': {}}])
def test_empty_search_returns_no_witness(
    matrix: dict[str, dict[str, Outcome]],
) -> None:
    """An empty search never proves equivalence or agreement."""
    assert select_witness(matrix) is None


def test_inconsistent_candidate_sets_are_rejected() -> None:
    """Every observation must evaluate the same active candidates."""
    matrix = {
        'complete': _row(Outcome.PASS, Outcome.FAIL),
        'incomplete': _row(Outcome.PASS),
    }

    with pytest.raises(InconsistentMatrixError):
        select_witness(matrix)


@pytest.mark.parametrize(
    ('answer', 'remaining'),
    [
        (Answer.ACCEPT, ('0', '2', '3', '4')),
        (Answer.REJECT, ('1', '2', '3', '4')),
        (Answer.DEFER, ('0', '1', '2', '3', '4')),
    ],
)
def test_only_opposite_definite_verdicts_are_excluded(
    answer: Answer,
    remaining: tuple[str, ...],
) -> None:
    """Do not use missing knowledge or a technical failure as evidence."""
    judgments = _row(
        Outcome.PASS,
        Outcome.FAIL,
        Outcome.UNKNOWN,
        Outcome.NOT_APPLICABLE,
        Outcome.ERROR,
    )
    original = judgments.copy()

    assert retain_candidates(judgments, answer) == remaining
    assert judgments == original


def test_all_candidates_may_be_excluded() -> None:
    """A new answer may contradict all current interpretations."""
    assert retain_candidates(_row(Outcome.FAIL), Answer.ACCEPT) == ()
