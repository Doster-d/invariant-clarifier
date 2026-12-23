"""Generate verification artifacts, assess readiness, and authorize G2."""

from __future__ import annotations

from collections.abc import Sequence

from reqstool_python_decorators.decorators.decorators import Requirements

from invariant_clarification.domain.candidates import OracleCandidate, Property
from invariant_clarification.domain.enums import CandidateStatus
from invariant_clarification.domain.errors import fail
from invariant_clarification.verification._artifacts import (
    AtddVerificationWrapper,
    GeneratedVerificationSet,
)
from invariant_clarification.verification._readiness import assess_readiness
from invariant_clarification.verification._records import (
    DecisionBasisEvidence,
    ImplementationAuthorization,
    OpenSpecChangeEvidence,
    PreparedCheckEvidence,
    RequirementRevision,
)


def _generated_candidate(
    requirement: RequirementRevision, property_id: str
) -> OracleCandidate | None:
    applicability = requirement.applicability_expression
    sufficiency = requirement.sufficiency_expression
    predicate = requirement.predicate_expression
    if not (applicability and sufficiency and predicate):
        return None
    return OracleCandidate(
        candidate_id=f'{requirement.requirement_id}:candidate',
        interpretation=requirement.interpretation or 'Generated verification candidate',
        property_revision=requirement.revision,
        property_id=property_id,
        scope=requirement.scope,
        required_data=requirement.required_data,
        applicability_expression=applicability,
        sufficiency_expression=sufficiency,
        predicate_expression=predicate,
        status=CandidateStatus.ACTIVE,
    )


@Requirements(
    'invariant-clarification:CORE_APP_0001',
    'invariant-clarification:CORE_APP_0001.1',
    'invariant-clarification:CORE_APP_0001.2',
)
def generate_verification_set(
    requirement: RequirementRevision,
) -> GeneratedVerificationSet:
    """Leave candidate and wrapper absent until all three expressions are supplied."""
    if not isinstance(requirement, RequirementRevision):
        fail(TypeError, 'requirement revision required')
    property_model = Property(
        property_id=f'{requirement.requirement_id}:property',
        revision=requirement.revision,
        description=requirement.description,
        scope=requirement.scope,
        required_data=requirement.required_data,
    )
    candidate = _generated_candidate(requirement, property_model.property_id)
    wrapper = (
        None
        if candidate is None
        else AtddVerificationWrapper(
            requirement_id=requirement.requirement_id,
            svc_ids=requirement.svc_ids,
            generated_set_revision=requirement.revision,
            candidate=candidate,
        )
    )
    return GeneratedVerificationSet(
        requirement_id=requirement.requirement_id,
        requirement_revision=requirement,
        revision=requirement.revision,
        property=property_model,
        candidate=candidate,
        wrapper=wrapper,
        svc_ids=requirement.svc_ids,
    )


def _prepared_checks(
    prepared_checks: Sequence[PreparedCheckEvidence],
) -> tuple[PreparedCheckEvidence, ...]:
    if not isinstance(prepared_checks, Sequence) or isinstance(
        prepared_checks,
        (str, bytes, bytearray),
    ):
        fail(TypeError, 'prepared check evidence sequence required')
    checks = tuple(prepared_checks)
    if not checks:
        fail(ValueError, 'readiness requires prepared checks')
    if any(not isinstance(check, PreparedCheckEvidence) for check in checks):
        fail(TypeError, 'prepared check evidence required')
    return checks


@Requirements('invariant-clarification:CORE_APP_0001.4')
def authorize_implementation(
    *,
    change: OpenSpecChangeEvidence,
    basis: DecisionBasisEvidence,
    requirement_revisions: Sequence[RequirementRevision],
    prepared_checks: Sequence[PreparedCheckEvidence],
    verification_set: GeneratedVerificationSet,
) -> ImplementationAuthorization:
    """Authorize only a ready set and prepared evidence bound to its exact revision.

    Raises:
        TypeError: If an evidence record has an invalid type.
        ValueError: If readiness, scope, traceability, or checks fail.
    """
    if not assess_readiness(verification_set).ready:
        fail(ValueError, 'readiness must pass before authorization')
    if not isinstance(change, OpenSpecChangeEvidence):
        fail(TypeError, 'change evidence required')
    if not isinstance(basis, DecisionBasisEvidence):
        fail(TypeError, 'basis evidence required')
    checks = _prepared_checks(prepared_checks)
    revisions = tuple(requirement_revisions)
    requirement = verification_set.requirement_revision
    if revisions != (requirement,):
        fail(ValueError, 'authorization requires exact verification revision')
    return ImplementationAuthorization(
        level='G2',
        change=change,
        requirement_revisions=revisions,
        basis=basis,
        prepared_checks=checks,
        generated_set_revision=verification_set.revision,
    )
