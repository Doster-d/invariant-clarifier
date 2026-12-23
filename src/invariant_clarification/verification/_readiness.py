"""Check readiness against generated artifacts and the CEL adapter."""

from __future__ import annotations

from reqstool_python_decorators.decorators.decorators import Requirements

from invariant_clarification.domain.candidates import OracleCandidate, Property
from invariant_clarification.domain.errors import fail
from invariant_clarification.oracle.evaluator import validate_candidate_expressions
from invariant_clarification.verification._artifacts import (
    ALLOWED_OBSERVATION_SHAPES,
    AtddVerificationWrapper,
    GeneratedVerificationSet,
)
from invariant_clarification.verification._records import (
    ReadinessDiagnostic,
    ReadinessResult,
    RequirementRevision,
)


def _mismatches(*details: tuple[bool, str, str]) -> list[ReadinessDiagnostic]:
    return [
        ReadinessDiagnostic(code, message)
        for failed, code, message in details
        if failed
    ]


def _set_diagnostics(
    verification_set: GeneratedVerificationSet,
) -> list[ReadinessDiagnostic]:
    requirement = verification_set.requirement_revision
    diagnostics: list[ReadinessDiagnostic] = []
    for label, expression in (
        ('applicability', requirement.applicability_expression),
        ('sufficiency', requirement.sufficiency_expression),
        ('predicate', requirement.predicate_expression),
    ):
        if expression is None:
            diagnostics.append(
                ReadinessDiagnostic(
                    'MISSING_EXPRESSION',
                    f'{label} expression required',
                ),
            )
        elif not expression:
            diagnostics.append(
                ReadinessDiagnostic(
                    'EMPTY_EXPRESSION',
                    f'{label} expression must not be empty',
                ),
            )
    diagnostics.extend(
        _mismatches(
            (
                not verification_set.svc_ids,
                'MISSING_SVC_ID',
                'at least one SVC ID required',
            ),
            (
                verification_set.property is None,
                'MISSING_PROPERTY',
                'property required',
            ),
            (
                verification_set.candidate is None,
                'MISSING_CANDIDATE',
                'candidate required',
            ),
            (
                verification_set.wrapper is None,
                'MISSING_WRAPPER',
                'ATDD wrapper required',
            ),
            (
                verification_set.requirement_id != requirement.requirement_id,
                'SET_REQUIREMENT_ID_MISMATCH',
                'set requirement ID must match requirement revision',
            ),
            (
                verification_set.revision != requirement.revision,
                'SET_REVISION_MISMATCH',
                'set revision must match requirement revision',
            ),
            (
                verification_set.svc_ids != requirement.svc_ids,
                'SET_SVC_IDS_MISMATCH',
                'set SVC IDs must match requirement revision',
            ),
        ),
    )
    return diagnostics


def _property_diagnostics(
    property_model: Property,
    requirement: RequirementRevision,
) -> list[ReadinessDiagnostic]:
    return _mismatches(
        (
            property_model.property_id != f'{requirement.requirement_id}:property',
            'PROPERTY_ID_MISMATCH',
            'property ID must bind to requirement ID',
        ),
        (
            property_model.revision != requirement.revision,
            'PROPERTY_REVISION_MISMATCH',
            'property revision must match requirement revision',
        ),
        (
            property_model.scope != requirement.scope,
            'PROPERTY_SCOPE_MISMATCH',
            'property scope must match requirement scope',
        ),
        (
            property_model.required_data != requirement.required_data,
            'PROPERTY_REQUIRED_DATA_MISMATCH',
            'property required data must match requirement revision',
        ),
    )


def _candidate_diagnostics(
    candidate: OracleCandidate,
    property_model: Property,
    requirement_id: str,
) -> list[ReadinessDiagnostic]:
    return _mismatches(
        (
            candidate.candidate_id != f'{requirement_id}:candidate',
            'CANDIDATE_ID_MISMATCH',
            'candidate ID must bind to requirement ID',
        ),
        (
            candidate.property_id not in (None, property_model.property_id),
            'CANDIDATE_PROPERTY_ID_MISMATCH',
            'candidate must refer to the current property',
        ),
        (
            candidate.property_revision != property_model.revision,
            'PROPERTY_REVISION_MISMATCH',
            'candidate and property revisions must match',
        ),
        (
            candidate.scope != property_model.scope,
            'CANDIDATE_SCOPE_MISMATCH',
            'candidate scope must match property scope',
        ),
        (
            candidate.required_data != property_model.required_data,
            'CANDIDATE_REQUIRED_DATA_MISMATCH',
            'candidate required data must match property',
        ),
    )


def _expression_binding_diagnostics(
    candidate: OracleCandidate,
    requirement: RequirementRevision,
) -> list[ReadinessDiagnostic]:
    expressions = (
        (
            requirement.applicability_expression,
            candidate.applicability_expression,
            'APPLICABILITY_EXPRESSION_MISMATCH',
        ),
        (
            requirement.sufficiency_expression,
            candidate.sufficiency_expression,
            'SUFFICIENCY_EXPRESSION_MISMATCH',
        ),
        (
            requirement.predicate_expression,
            candidate.predicate_expression,
            'PREDICATE_EXPRESSION_MISMATCH',
        ),
    )
    mismatch = 'candidate expression must match requirement revision'
    return [
        ReadinessDiagnostic(code, mismatch)
        for required, supplied, code in expressions
        if required != supplied
    ]


def _wrapper_diagnostics(
    wrapper: AtddVerificationWrapper,
    verification_set: GeneratedVerificationSet,
) -> list[ReadinessDiagnostic]:
    diagnostics = _mismatches(
        (
            wrapper.requirement_id != verification_set.requirement_id,
            'WRAPPER_REQUIREMENT_ID_MISMATCH',
            'wrapper requirement ID must match set',
        ),
        (
            wrapper.svc_ids != verification_set.svc_ids,
            'WRAPPER_SVC_IDS_MISMATCH',
            'wrapper SVC IDs must match set',
        ),
        (
            wrapper.generated_set_revision != verification_set.revision,
            'WRAPPER_REVISION_MISMATCH',
            'wrapper revision must match set',
        ),
        (
            wrapper.candidate != verification_set.candidate,
            'WRAPPER_CANDIDATE_MISMATCH',
            'wrapper candidate must match set candidate',
        ),
    )
    if not all(
        shape in wrapper.supported_observation_shapes
        for shape in ALLOWED_OBSERVATION_SHAPES
    ):
        diagnostics.append(
            ReadinessDiagnostic(
                'UNSUPPORTED_OBSERVATION_SHAPE',
                'wrapper does not support all observation shapes',
            ),
        )
    diagnostics.extend(
        ReadinessDiagnostic('TECHNICAL_ORACLE_ERROR', message)
        for message in validate_candidate_expressions(wrapper.candidate)
    )
    return diagnostics


@Requirements(
    'invariant-clarification:CORE_APP_0001',
    'invariant-clarification:CORE_APP_0001.3',
)
def assess_readiness(verification_set: GeneratedVerificationSet) -> ReadinessResult:
    """Check that the set is complete, exactly bound, and has compilable CEL."""
    if not isinstance(verification_set, GeneratedVerificationSet):
        fail(TypeError, 'verification set required')
    requirement = verification_set.requirement_revision
    property_model = verification_set.property
    candidate = verification_set.candidate
    wrapper = verification_set.wrapper
    diagnostics = _set_diagnostics(verification_set)
    if property_model is not None:
        diagnostics.extend(_property_diagnostics(property_model, requirement))
        if candidate is not None:
            diagnostics.extend(
                _candidate_diagnostics(
                    candidate,
                    property_model,
                    verification_set.requirement_id,
                ),
            )
    if candidate is not None:
        diagnostics.extend(_expression_binding_diagnostics(candidate, requirement))
    if wrapper is not None:
        diagnostics.extend(_wrapper_diagnostics(wrapper, verification_set))
    return ReadinessResult(ready=not diagnostics, diagnostics=tuple(diagnostics))
