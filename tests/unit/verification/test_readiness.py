"""Verify readiness diagnostics and recovery for generated verification sets."""

from dataclasses import replace
from typing import cast

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.unit.verification.fixtures import make_revision

from invariant_clarification import (
    CandidateStatus,
    GeneratedVerificationSet,
    ReadinessDiagnostic,
    ReadinessResult,
    assess_readiness,
    generate_verification_set,
)
from invariant_clarification.domain.candidates import OracleCandidate, Property

_INPUT_ONLY = ('input',)


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')  # noqa: WPS226
def test_readiness_accepts_restored_candidate() -> None:
    """Accept an equal candidate restored as a distinct immutable record."""
    artifacts = generate_verification_set(make_revision())
    assert artifacts.candidate is not None
    assert artifacts.wrapper is not None
    restored = OracleCandidate.from_dict(artifacts.candidate.to_dict())
    assert restored == artifacts.candidate
    assert restored is not artifacts.candidate

    wrapper = replace(artifacts.wrapper, candidate=restored)
    assert assess_readiness(replace(artifacts, wrapper=wrapper)).ready


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')  # noqa: WPS226
def test_readiness_blocks_incomplete_set() -> None:
    """Report incomplete fields and candidate revision mismatches."""
    artifacts = generate_verification_set(make_revision())
    incomplete = replace(
        artifacts,
        property=Property(
            property_id='property',
            revision=1,
            description='description',
            scope='scope',
            required_data=_INPUT_ONLY,
        ),
        candidate=OracleCandidate(
            candidate_id='candidate',
            interpretation='interpretation',
            property_revision=2,
            scope='scope',
            required_data=_INPUT_ONLY,
            applicability_expression='true',
            sufficiency_expression='true',
            predicate_expression='true',
            status=CandidateStatus.ACTIVE,
        ),
        wrapper=None,
        svc_ids=(),
    )

    readiness = assess_readiness(incomplete)

    assert not readiness.ready
    assert {diagnostic.code for diagnostic in readiness.diagnostics} >= {
        'MISSING_SVC_ID',
        'PROPERTY_REVISION_MISMATCH',
        'MISSING_WRAPPER',
    }


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')  # noqa: WPS226
def test_readiness_reports_broken_bindings() -> None:
    """Records can be valid individually and still come from incompatible revisions."""
    artifacts = generate_verification_set(make_revision())
    assert artifacts.property is not None
    assert artifacts.candidate is not None
    assert artifacts.wrapper is not None
    mixed = replace(
        artifacts,
        requirement_id='OTHER',
        requirement_revision=replace(
            artifacts.requirement_revision,
            sufficiency_expression='false',
            predicate_expression='result == input',
        ),
        revision=2,
        svc_ids=('SVC_OTHER',),
        property=replace(
            artifacts.property,
            revision=2,
            scope='other scope',
            required_data=('input', 'exception'),
        ),
        candidate=replace(
            artifacts.candidate,
            property_id='foreign',
            property_revision=3,
            scope='candidate scope',
            required_data=_INPUT_ONLY,
            applicability_expression='false',
            predicate_expression='input == result',
        ),
        wrapper=replace(
            artifacts.wrapper,
            requirement_id='WRAPPER_REQUIREMENT',
            svc_ids=('SVC_WRAPPER',),
            generated_set_revision=4,
        ),
    )

    readiness = assess_readiness(mixed)

    assert not readiness.ready
    assert {entry.code for entry in readiness.diagnostics} >= {
        'SET_REQUIREMENT_ID_MISMATCH',
        'SET_REVISION_MISMATCH',
        'SET_SVC_IDS_MISMATCH',
        'PROPERTY_REVISION_MISMATCH',
        'PROPERTY_SCOPE_MISMATCH',
        'PROPERTY_REQUIRED_DATA_MISMATCH',
        'CANDIDATE_PROPERTY_ID_MISMATCH',
        'CANDIDATE_SCOPE_MISMATCH',
        'CANDIDATE_REQUIRED_DATA_MISMATCH',
        'WRAPPER_REQUIREMENT_ID_MISMATCH',
        'WRAPPER_SVC_IDS_MISMATCH',
        'WRAPPER_REVISION_MISMATCH',
        'WRAPPER_CANDIDATE_MISMATCH',
        'APPLICABILITY_EXPRESSION_MISMATCH',
        'SUFFICIENCY_EXPRESSION_MISMATCH',
        'PREDICATE_EXPRESSION_MISMATCH',
    }


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')  # noqa: WPS226
def test_readiness_recovers_when_property_returns() -> None:
    """A candidate and working wrapper do not substitute for the property."""
    artifacts = generate_verification_set(make_revision())

    readiness = assess_readiness(replace(artifacts, property=None))

    assert readiness == ReadinessResult(
        ready=False,
        diagnostics=(
            ReadinessDiagnostic(code='MISSING_PROPERTY', message='property required'),
        ),
    )
    assert assess_readiness(artifacts) == ReadinessResult(ready=True)


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')  # noqa: WPS226
def test_readiness_requires_generated_set() -> None:
    """An accepted revision alone does not provide readiness evidence."""
    with pytest.raises(TypeError, match='verification set required'):
        assess_readiness(cast(GeneratedVerificationSet, make_revision()))


@pytest.mark.parametrize(
    ('overrides', 'error_type', 'message'),
    [
        ({'ready': True}, ValueError, 'ready must equal not diagnostics'),
        ({'diagnostics': ()}, ValueError, 'ready must equal not diagnostics'),
        ({'ready': 0}, TypeError, 'ready boolean required'),
        ({'diagnostics': 'not ready'}, TypeError, 'diagnostics sequence required'),
        ({'diagnostics': ('not ready',)}, TypeError, 'readiness diagnostics required'),
    ],
)
def test_invalid_readiness_records(
    overrides: dict[str, object],
    error_type: type[Exception],
    message: str,
) -> None:
    """A ready flag cannot misrepresent, omit, or replace its diagnostics."""
    artifacts = generate_verification_set(make_revision())
    readiness = assess_readiness(replace(artifacts, wrapper=None))

    with pytest.raises(error_type, match=message):
        replace(readiness, **overrides)
