"""Verify generation from accepted requirement revisions."""

from dataclasses import replace
from typing import cast

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.unit.verification.fixtures import (
    REQUIREMENT_ID,
    SVC_IDS,
    UNCHANGED_PREDICATE,
    make_revision,
)

from invariant_clarification import (
    AtddVerificationWrapper,
    ClarificationSession,
    RequirementRevision,
    generate_verification_set,
)
from invariant_clarification.domain.candidates import OracleCandidate


@SVCs('invariant-clarification:SVC_CORE_APP_0001.1')
def test_generation_is_deterministic() -> None:
    """Generate supplied expressions without deriving semantics from prose."""
    first = generate_verification_set(make_revision())
    second = generate_verification_set(make_revision())
    assert first == second
    assert first.property is not None
    assert first.candidate is not None
    assert (
        first.property.revision,
        first.candidate.property_revision,
        first.candidate.property_id,
        first.candidate.applicability_expression,
        first.candidate.sufficiency_expression,
        first.candidate.predicate_expression,
    ) == (1, 1, first.property.property_id, 'true', 'true', UNCHANGED_PREDICATE)
    assert (first.requirement_id, first.svc_ids) == (REQUIREMENT_ID, SVC_IDS)


def test_generated_candidate_stays_with_property() -> None:
    """Reject a serialized generated candidate under a different property."""
    origin = generate_verification_set(make_revision())
    target = generate_verification_set(
        replace(make_revision(), requirement_id='CORE_APP_0002')
    )
    assert origin.candidate is not None
    assert target.property is not None
    candidate = OracleCandidate.from_dict(origin.candidate.to_dict())

    with pytest.raises(ValueError, match='another property'):
        ClarificationSession(
            project_id='verification',
            session_id='other-property',
            property_spec=target.property,
            candidates=(candidate,),
        )


@pytest.mark.parametrize(
    ('overrides', 'message'),
    [({'revision': 0}, 'revision'), ({'required_data': ('unknown',)}, 'supported')],
)
@SVCs('invariant-clarification:SVC_CORE_APP_0001.1')
def test_generation_rejects_invalid_requirement(
    overrides: dict[str, object],
    message: str,
) -> None:
    """Reject an unversioned requirement or one the evaluator cannot observe."""
    with pytest.raises(ValueError, match=message):
        replace(make_revision(), **overrides)


@SVCs('invariant-clarification:SVC_CORE_APP_0001.1')
def test_generation_requires_accepted_revision() -> None:
    """A property artifact cannot replace the accepted requirement revision."""
    verification_set = generate_verification_set(make_revision())
    assert verification_set.property is not None

    with pytest.raises(TypeError, match='requirement revision required'):
        generate_verification_set(cast(RequirementRevision, verification_set.property))


@pytest.mark.parametrize(
    ('artifact_slot', 'message'),
    [
        ('requirement_revision', 'requirement revision required'),
        ('property', 'property record required'),
        ('candidate', 'candidate record required'),
        ('wrapper', 'wrapper record required'),
    ],
)
def test_set_rejects_unrestored_artifact(artifact_slot: str, message: str) -> None:
    """A draft may omit artifacts but cannot contain unhydrated payloads."""
    verification_set = generate_verification_set(make_revision())

    with pytest.raises(TypeError, match=message):
        replace(verification_set, **{artifact_slot: {'revision': 1}})


@SVCs('invariant-clarification:SVC_CORE_APP_0001.2')
def test_wrapper_requires_candidate_record() -> None:
    """Reject an invalid candidate before CEL evaluation."""
    artifacts = generate_verification_set(make_revision())
    assert artifacts.property is not None
    with pytest.raises(TypeError, match='candidate'):
        AtddVerificationWrapper(
            requirement_id=REQUIREMENT_ID,
            svc_ids=SVC_IDS,
            generated_set_revision=1,
            candidate=cast(OracleCandidate, artifacts.property),
        )
