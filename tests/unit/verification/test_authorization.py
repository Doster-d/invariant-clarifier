"""Verify G2 authority only for the exact prepared change and revision."""

from collections import UserList
from dataclasses import replace
from typing import Final, cast

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.unit.verification.fixtures import (
    CHANGE_ID,
    CHECK_ID,
    PREPARED_CHECKS,
    AuthorizationRequest,
    make_authorization_request,
    make_revision,
)

from invariant_clarification import assess_readiness, authorize_implementation

_CHANGE: Final = 'change'
_BASIS: Final = 'basis'
_REVISIONS: Final = 'requirement_revisions'
_CHECK_SEQUENCE = 'prepared check evidence sequence required'
_WRONG_TRACE = 'evidence requirement traceability does not match'


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
def test_draft_never_authorizes_implementation() -> None:
    """Preparation evidence is insufficient until explicit expressions are accepted."""
    draft = replace(
        make_revision(),
        interpretation=None,
        applicability_expression=None,
        sufficiency_expression=None,
        predicate_expression=None,
    )
    proposed = make_authorization_request(draft)
    artifacts = proposed['verification_set']
    assert artifacts.property is not None
    assert artifacts.candidate is None
    assert artifacts.wrapper is None

    readiness = assess_readiness(artifacts)
    assert not readiness.ready
    assert {diagnostic.code for diagnostic in readiness.diagnostics} >= {
        'MISSING_EXPRESSION',
        'MISSING_CANDIDATE',
        'MISSING_WRAPPER',
    }
    with pytest.raises(ValueError, match='readiness must pass before authorization'):
        authorize_implementation(**proposed)


@SVCs('invariant-clarification:SVC_CORE_APP_0001.4')
def test_authorization_binds_prepared_change() -> None:
    """Issue G2 for exactly the revision, decision, checks, and scope reviewed."""
    prepared = make_authorization_request(make_revision())
    authority = authorize_implementation(**prepared)
    assert (authority.level, authority.change_id, authority.scope) == (
        'G2',
        CHANGE_ID,
        'service operation',
    )
    assert authority.basis == prepared[_BASIS]
    assert authority.prepared_checks == prepared[PREPARED_CHECKS]
    assert authority.requirement_revisions == prepared[_REVISIONS]
    assert authority.generated_set_revision == 1

    with pytest.raises(ValueError, match='readiness requires prepared checks'):
        authorize_implementation(**{**prepared, 'prepared_checks': ()})


@SVCs('invariant-clarification:SVC_CORE_APP_0001.4')
def test_authorization_snapshots_check_sequence() -> None:
    """Keep the prepared evidence even if the caller later edits its sequence."""
    prepared = make_authorization_request(make_revision())
    checks = prepared[PREPARED_CHECKS]
    mutable_checks = UserList(checks)
    prepared[PREPARED_CHECKS] = mutable_checks

    authority = authorize_implementation(**prepared)
    mutable_checks.clear()

    assert authority.prepared_checks == checks


@SVCs('invariant-clarification:SVC_CORE_APP_0001.4')
def test_authorization_distinguishes_expected_red() -> None:
    """Require confirmation before accepting an expected mismatch as prepared."""
    prepared = make_authorization_request(make_revision())
    check = prepared[PREPARED_CHECKS][0]
    prepared[PREPARED_CHECKS] = (replace(check, passed=False),)
    with pytest.raises(ValueError, match='not technically prepared'):
        authorize_implementation(**prepared)

    expected = replace(check, passed=False, expected_mismatch=True)
    prepared[PREPARED_CHECKS] = (expected,)
    authority = authorize_implementation(**prepared)

    assert authority.level == 'G2'
    assert not authority.prepared_checks[0].passed
    assert authority.prepared_checks[0].expected_mismatch


@pytest.mark.parametrize(
    ('overrides', 'message'),
    [
        ({_CHANGE: {'change_id': CHANGE_ID}}, 'change evidence required'),
        ({_BASIS: {'basis_id': 'decision-1'}}, 'basis evidence required'),
        ({PREPARED_CHECKS: CHECK_ID}, _CHECK_SEQUENCE),
        ({PREPARED_CHECKS: {CHECK_ID: True}}, _CHECK_SEQUENCE),
        ({PREPARED_CHECKS: ({'passed': True},)}, 'prepared check evidence required'),
    ],
)
def test_authorization_requires_typed_evidence(
    overrides: dict[str, object],
    message: str,
) -> None:
    """A ready set does not authorize implementation using unchecked payloads."""
    prepared = make_authorization_request(make_revision())
    unvalidated = cast(AuthorizationRequest, {**prepared, **overrides})

    with pytest.raises(TypeError, match=message):
        authorize_implementation(**unvalidated)


@pytest.mark.parametrize(
    ('revision_update', 'include_original'),
    [
        ({'revision': 2}, False),
        ({'predicate_expression': 'result != input'}, False),
        ({'requirement_id': 'CORE_APP_0002', 'svc_ids': ('SVC_CORE_APP_0002',)}, True),
    ],
    ids=['different-revision', 'conflicting-content', 'additional-requirement'],
)
def test_authorization_requires_exact_revision(
    revision_update: dict[str, object],
    *,
    include_original: bool,
) -> None:
    """Neither a matching revision number nor extra requirements extend G2."""
    original = make_revision()
    prepared = make_authorization_request(original)
    other = replace(original, **revision_update)
    prepared[_REVISIONS] = (original, other) if include_original else (other,)

    with pytest.raises(
        ValueError, match='authorization requires exact verification revision'
    ):
        authorize_implementation(**prepared)


@pytest.mark.parametrize('evidence_slot', [_CHANGE, _BASIS])
@pytest.mark.parametrize(
    ('overrides', 'message'),
    [
        ({'scope': 'other scope'}, 'authorization scope does not match'),
        ({'revision': 2}, _WRONG_TRACE),
        ({'svc_ids': ('SVC_OTHER',)}, _WRONG_TRACE),
    ],
)
def test_authorization_rejects_unbound_evidence(
    evidence_slot: str,
    overrides: dict[str, object],
    message: str,
) -> None:
    """Well-formed evidence from another scope, revision, or SVC is not transferable."""
    prepared = make_authorization_request(make_revision())
    if evidence_slot == _CHANGE:
        prepared[_CHANGE] = replace(prepared[_CHANGE], **overrides)
    else:
        prepared[_BASIS] = replace(prepared[_BASIS], **overrides)

    with pytest.raises(ValueError, match=message):
        authorize_implementation(**prepared)
