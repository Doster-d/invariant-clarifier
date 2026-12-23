"""Verify native CEL failures and distinguish them from evaluator bugs."""

from itertools import repeat
from unittest.mock import Mock

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.unit.fixtures import make_candidate

from invariant_clarification import Observation, evaluate_candidate
from invariant_clarification.oracle import _cel, evaluator

_CANDIDATE_ID = 'C1'
_RESULT_NAME = 'result'
_CODEPOINT_LIMIT = 100_000
_COMPREHENSION_LIMIT = 10_000


def test_programming_failure_propagates(monkeypatch: pytest.MonkeyPatch) -> None:
    """Propagate a programming failure outside the native expression boundary."""
    message = 'unexpected environment failure'
    monkeypatch.setattr(_cel, '_environment', Mock(side_effect=RuntimeError(message)))
    candidate = make_candidate(_CANDIDATE_ID, 'candidate', 'result == 0')
    with pytest.raises(RuntimeError, match=message):
        evaluator.validate_candidate_expressions(candidate)
    with pytest.raises(RuntimeError, match=message):
        evaluate_candidate(candidate, Observation.from_value({_RESULT_NAME: 0}))


@pytest.mark.parametrize(
    ('predicate', 'observed_value', 'diagnostic'),
    [
        (
            'true'.rjust(_CODEPOINT_LIMIT + 1),
            [],
            (
                'predicate: INVALID_ARGUMENT: expression is larger than codepoint '
                'limit 100000 [INVALID_ARGUMENT]'
            ),
        ),
        (
            'result.all(x, x == 0)',
            list(repeat(0, _COMPREHENSION_LIMIT + 1)),
            'predicate: INTERNAL: Iteration budget exceeded [INTERNAL]',
        ),
        (
            'result.item == 1',
            {},
            'predicate must return a boolean',
        ),
    ],
)
@SVCs(
    'invariant-clarification:SVC_CORE_0001',
    'invariant-clarification:SVC_CORE_APP_0002.1',
)
def test_native_failure_is_error(
    predicate: str, observed_value: list[int] | dict[str, int], diagnostic: str
) -> None:
    """Return the existing CEL failure diagnostic and preserve completed stages."""
    evaluation = evaluate_candidate(
        make_candidate(_CANDIDATE_ID, 'candidate', predicate),
        Observation.from_value({_RESULT_NAME: observed_value}),
    )

    assert evaluation.to_dict() == {
        'candidate_id': _CANDIDATE_ID,
        'verdict': 'ERROR',
        'diagnostics': [diagnostic],
        'applicable': True,
        'sufficient': True,
    }
