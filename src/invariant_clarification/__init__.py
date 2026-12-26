"""Clarify software invariants and derive traceable checks with AI agents."""

from importlib import import_module
from typing import TYPE_CHECKING

from invariant_clarification.domain.candidates import OracleCandidate as OracleCandidate
from invariant_clarification.domain.candidates import Property as Property
from invariant_clarification.domain.enums import CandidateStatus as CandidateStatus
from invariant_clarification.domain.enums import (
    ClarificationAnswer as ClarificationAnswer,
)
from invariant_clarification.domain.enums import PropertyStatus as PropertyStatus
from invariant_clarification.domain.enums import Verdict as Verdict
from invariant_clarification.domain.errors import (
    CandidateConflictError as CandidateConflictError,
)
from invariant_clarification.domain.errors import (
    InvalidObservationError as InvalidObservationError,
)
from invariant_clarification.domain.errors import (
    PersistenceConflictError as PersistenceConflictError,
)
from invariant_clarification.domain.errors import fail as fail
from invariant_clarification.domain.evaluation import (
    CommonOracleResult as CommonOracleResult,
)
from invariant_clarification.domain.evaluation import Evaluation as Evaluation
from invariant_clarification.domain.observation import Observation as Observation
from invariant_clarification.domain.types import JsonObject as JsonObject
from invariant_clarification.domain.types import JsonValue as JsonValue
from invariant_clarification.result import (
    validate_common_oracle_result as validate_common_oracle_result,
)

if TYPE_CHECKING:
    from invariant_clarification.demo import duplicate_removal_session
    from invariant_clarification.oracle.evaluator import evaluate_candidate
    from invariant_clarification.session import (
        ApprovedRule,
        ClarificationDecision,
        ClarificationSession,
        DistinguishingQuestion,
        EvaluatedObservation,
        new_session_id,
        select_distinguishing_question,
    )
    from invariant_clarification.verification import (  # noqa: WPS235
        AtddVerificationResult,
        AtddVerificationWrapper,
        DecisionBasisEvidence,
        GeneratedVerificationSet,
        ImplementationAuthorization,
        OpenSpecChangeEvidence,
        PreparedCheckEvidence,
        ReadinessDiagnostic,
        ReadinessResult,
        RequirementRevision,
        assess_readiness,
        authorize_implementation,
        generate_verification_set,
    )

__all__ = (  # noqa: WPS410
    'ApprovedRule',
    'AtddVerificationResult',
    'AtddVerificationWrapper',
    'CandidateConflictError',
    'CandidateStatus',
    'ClarificationAnswer',
    'ClarificationDecision',
    'ClarificationSession',
    'CommonOracleResult',
    'DecisionBasisEvidence',
    'DistinguishingQuestion',
    'EvaluatedObservation',
    'Evaluation',
    'GeneratedVerificationSet',
    'ImplementationAuthorization',
    'InvalidObservationError',
    'JsonObject',
    'JsonValue',
    'Observation',
    'OpenSpecChangeEvidence',
    'OracleCandidate',
    'PersistenceConflictError',
    'PreparedCheckEvidence',
    'Property',
    'PropertyStatus',
    'ReadinessDiagnostic',
    'ReadinessResult',
    'RequirementRevision',
    'Verdict',
    'assess_readiness',
    'authorize_implementation',
    'duplicate_removal_session',
    'evaluate_candidate',
    'fail',
    'generate_verification_set',
    'new_session_id',
    'select_distinguishing_question',
    'validate_common_oracle_result',
)


def __getattr__(name: str) -> object:  # noqa: WPS413 - lazy public exports
    """Load workflow exports on demand without initializing them for model imports."""
    if name == 'duplicate_removal_session':
        return import_module('.demo', __name__).duplicate_removal_session
    if name == 'evaluate_candidate':
        return import_module('.oracle.evaluator', __name__).evaluate_candidate
    if name in {
        'AtddVerificationResult',
        'AtddVerificationWrapper',
        'DecisionBasisEvidence',
        'GeneratedVerificationSet',
        'ImplementationAuthorization',
        'OpenSpecChangeEvidence',
        'PreparedCheckEvidence',
        'ReadinessDiagnostic',
        'ReadinessResult',
        'RequirementRevision',
        'assess_readiness',
        'authorize_implementation',
        'generate_verification_set',
    }:
        return getattr(import_module('.verification', __name__), name)
    if name in {
        'ApprovedRule',
        'ClarificationDecision',
        'ClarificationSession',
        'DistinguishingQuestion',
        'EvaluatedObservation',
        'new_session_id',
        'select_distinguishing_question',
    }:
        return getattr(import_module('.session', __name__), name)
    message = f'module {__name__!r} has no attribute {name!r}'
    raise AttributeError(message)
