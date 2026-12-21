"""Build accepted revisions and traceable evidence for verification tests."""

from collections.abc import Sequence
from typing import Final, TypedDict

from invariant_clarification import (
    DecisionBasisEvidence,
    GeneratedVerificationSet,
    OpenSpecChangeEvidence,
    PreparedCheckEvidence,
    RequirementRevision,
    generate_verification_set,
)

REQUIREMENT_ID = 'CORE_APP_0001'
SVC_IDS = ('SVC_CORE_APP_0001',)
UNCHANGED_PREDICATE = 'result == input || exception != null'
CHANGE_ID = 'change-1'
CHECK_ID = 'check-1'
PREPARED_CHECKS: Final = 'prepared_checks'


class _Binding(TypedDict):
    scope: str
    requirement_id: str
    revision: int
    svc_ids: tuple[str, ...]


class AuthorizationRequest(TypedDict):
    """Gather the exact revision, evidence, and generated artifacts for G2."""

    change: OpenSpecChangeEvidence
    basis: DecisionBasisEvidence
    prepared_checks: Sequence[PreparedCheckEvidence]
    requirement_revisions: Sequence[RequirementRevision]
    verification_set: GeneratedVerificationSet


def make_revision() -> RequirementRevision:
    """Supply a requirement whose result must equal its input on return."""
    return RequirementRevision(
        requirement_id=REQUIREMENT_ID,
        revision=1,
        description='Return a result for each input.',
        scope='service operation',
        required_data=('input', 'result'),
        svc_ids=SVC_IDS,
        interpretation='Return the input unchanged.',
        applicability_expression='true',
        sufficiency_expression='true',
        predicate_expression=UNCHANGED_PREDICATE,
    )


def make_authorization_request(
    requirement: RequirementRevision,
) -> AuthorizationRequest:
    """Prepare genuine change, decision, and check evidence for one revision."""
    binding = _Binding(
        scope=requirement.scope,
        requirement_id=requirement.requirement_id,
        revision=requirement.revision,
        svc_ids=requirement.svc_ids,
    )
    return AuthorizationRequest(
        change=OpenSpecChangeEvidence(change_id=CHANGE_ID, **binding),
        basis=DecisionBasisEvidence(basis_id='decision-1', **binding),
        prepared_checks=(
            PreparedCheckEvidence(
                check_id=CHECK_ID,
                change_id=CHANGE_ID,
                passed=True,
                **binding,
            ),
        ),
        requirement_revisions=(requirement,),
        verification_set=generate_verification_set(requirement),
    )
