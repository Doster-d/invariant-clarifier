"""Verify expression integrity before generated artifacts can become ready."""

from dataclasses import replace

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.unit.verification.fixtures import make_revision

from invariant_clarification import assess_readiness, generate_verification_set
from invariant_clarification.domain.candidates import OracleCandidate


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
def test_readiness_reports_empty_expression() -> None:
    """Report a draft whose requirement supplies an empty predicate."""
    artifacts = generate_verification_set(
        replace(make_revision(), predicate_expression=''),
    )

    readiness = assess_readiness(artifacts)

    assert not readiness.ready
    assert any(entry.code == 'EMPTY_EXPRESSION' for entry in readiness.diagnostics)
    assert artifacts.candidate is None
    assert artifacts.wrapper is None


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
def test_readiness_compiles_each_expression() -> None:
    """Report invalid later CEL even when applicability is false."""
    requirement = replace(
        make_revision(),
        applicability_expression='false',
        sufficiency_expression='result ==',
        predicate_expression='result ==',
    )

    readiness = assess_readiness(generate_verification_set(requirement))

    assert not readiness.ready
    technical_errors = [
        entry.message
        for entry in readiness.diagnostics
        if entry.code == 'TECHNICAL_ORACLE_ERROR'
    ]
    assert {message.split(':', 1)[0] for message in technical_errors} == {
        'sufficiency',
        'predicate',
    }


@pytest.mark.parametrize('expression', ['', 5])
def test_restore_rejects_bad_expression(expression: object) -> None:
    """Reject malformed CEL text before a restored candidate can reach readiness."""
    candidate = generate_verification_set(make_revision()).candidate
    assert candidate is not None
    serialized = {**candidate.to_dict(), 'predicate_expression': expression}

    with pytest.raises(ValueError, match='predicate_expression'):
        OracleCandidate.from_dict(serialized)
