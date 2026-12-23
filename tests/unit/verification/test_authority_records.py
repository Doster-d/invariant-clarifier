"""Verify preparation and authority record invariants at construction."""

from dataclasses import replace

import pytest
from tests.unit.verification.fixtures import (
    CHANGE_ID,
    CHECK_ID,
    PREPARED_CHECKS,
    make_authorization_request,
    make_revision,
)

from invariant_clarification import authorize_implementation

_CHECK_EVIDENCE = 'prepared check evidence required'
_REQUIREMENT_EVIDENCE = 'requirement revisions required'
_EXACT_REVISION = 'authorization requires exact verification revision'


@pytest.mark.parametrize(
    ('overrides', 'error_type', 'message'),
    [
        ({'passed': 1}, TypeError, 'passed boolean required'),
        (
            {'expected_mismatch': 'false'},
            TypeError,
            'expected mismatch boolean required',
        ),
        (
            {'expected_mismatch': True},
            ValueError,
            'an expected mismatch is not a passing check',
        ),
    ],
)
def test_check_requires_unambiguous_outcome(
    overrides: dict[str, object],
    error_type: type[Exception],
    message: str,
) -> None:
    """Truthy values and contradictory outcomes do not establish preparation."""
    prepared = make_authorization_request(make_revision())
    check = prepared[PREPARED_CHECKS][0]

    with pytest.raises(error_type, match=message):
        replace(check, **overrides)


@pytest.mark.parametrize(
    ('overrides', 'message'),
    [
        ({'passed': False}, 'not technically prepared'),
        ({'change_id': 'unrelated-change'}, 'prepared check evidence does not match'),
        ({'scope': 'unrelated scope'}, 'prepared check evidence does not match'),
        ({'revision': 2}, 'prepared check evidence does not match'),
    ],
)
def test_g2_revalidates_prepared_checks(
    overrides: dict[str, object], message: str
) -> None:
    """Reconstruct G2 only with a prepared check bound to the exact change."""
    prepared = make_authorization_request(make_revision())
    authorization = authorize_implementation(**prepared)
    altered = replace(authorization.prepared_checks[0], **overrides)

    with pytest.raises(ValueError, match=message):
        replace(authorization, prepared_checks=(altered,))


@pytest.mark.parametrize(
    ('overrides', 'error_type', 'message'),
    [
        ({'level': 'G1'}, ValueError, 'level must be G2'),
        ({'change': CHANGE_ID}, TypeError, 'change evidence required'),
        ({'basis': 'decision-1'}, TypeError, 'basis evidence required'),
        ({'requirement_revisions': ()}, ValueError, _REQUIREMENT_EVIDENCE),
        ({'requirement_revisions': (1,)}, ValueError, _REQUIREMENT_EVIDENCE),
        ({'generated_set_revision': 2}, ValueError, _EXACT_REVISION),
        ({PREPARED_CHECKS: ()}, ValueError, _CHECK_EVIDENCE),
        ({PREPARED_CHECKS: (CHECK_ID,)}, ValueError, _CHECK_EVIDENCE),
    ],
)
def test_restored_authorization_revalidates(
    overrides: dict[str, object],
    error_type: type[Exception],
    message: str,
) -> None:
    """Restoring a G2 record cannot bypass its authorization invariants."""
    prepared = make_authorization_request(make_revision())
    authorization = authorize_implementation(**prepared)

    with pytest.raises(error_type, match=message):
        replace(authorization, **overrides)
