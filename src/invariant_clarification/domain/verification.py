"""Traceable requirement verification generation and readiness gates."""

# flake8: noqa: WPS201, WPS202, WPS602, WPS338
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import cast

from reqstool_python_decorators.decorators.decorators import Requirements

from invariant_clarification.domain.candidates import OracleCandidate, Property
from invariant_clarification.domain.enums import CandidateStatus, Verdict
from invariant_clarification.domain.errors import fail
from invariant_clarification.domain.evaluation import Evaluation
from invariant_clarification.domain.observation import Observation
from invariant_clarification.domain.validation import (
    required_revision,
    required_string,
    string_tuple,
)
from invariant_clarification.oracle.evaluator import (
    SUPPORTED_VARIABLES,
    evaluate_candidate,
    validate_candidate_expressions,
)

_ALLOWED_OBSERVATION_SHAPES = ('return', 'expected-exception', 'observation-error')


def _artifact_id(candidate: object, name: str) -> str:
    """Validate one traceable artifact identifier."""
    value = required_string(candidate, name)
    if any(character.isspace() for character in value):
        fail(ValueError, f'{name} must not contain whitespace')
    return value


def _validated_svc_ids(
    candidate: object,
    *,
    allow_empty: bool = False,
) -> tuple[str, ...]:
    """Validate SVC identifiers without allowing whitespace."""
    services = string_tuple(candidate, 'svc_ids', allow_empty=allow_empty)
    if any(any(character.isspace() for character in svc) for svc in services):
        fail(ValueError, 'svc_ids must not contain whitespace')
    return services


def _required_traceability_ids(
    requirement_id: object,
    svc_ids: object,
) -> tuple[str, tuple[str, ...]]:
    """Validate requirement and SVC traceability identifiers."""
    requirement = _artifact_id(requirement_id, 'requirement_id')
    return requirement, _validated_svc_ids(svc_ids)


def _optional_string(candidate: object, name: str) -> str | None:
    """Validate an optional string field."""
    if candidate is not None and not isinstance(candidate, str):
        fail(TypeError, f'{name} string or None required')
    return candidate


@dataclass(frozen=True, slots=True)
class RequirementRevision:
    """Describe one accepted, versioned requirement input.

    Args:
        requirement_id: Reqstool requirement identifier.
        revision: Positive requirement revision.
        description: Accepted requirement text. It is not interpreted by the generator.
        scope: Scope in which the requirement applies.
        required_data: Field names available to observations.
        svc_ids: Reqstool verification cases linked to the requirement.
        interpretation: Optional human-readable candidate interpretation.
        applicability_expression: Optional CEL applicability expression.
        sufficiency_expression: Optional CEL data-sufficiency expression.
        predicate_expression: Optional CEL property predicate expression.

    Example:
        A requirement without expressions produces only a property. The generator
        never turns prose into an invented predicate.
    """

    requirement_id: str
    revision: int
    description: str
    scope: str
    required_data: tuple[str, ...]
    svc_ids: tuple[str, ...]
    interpretation: str | None = None
    applicability_expression: str | None = None
    sufficiency_expression: str | None = None
    predicate_expression: str | None = None

    def __post_init__(self) -> None:
        """Validate and normalize revision fields."""
        requirement_id, svc_ids = _required_traceability_ids(
            self.requirement_id,
            self.svc_ids,
        )
        required_revision(self.revision)
        required_string(self.description, 'description')
        required_string(self.scope, 'scope')
        required_data = string_tuple(self.required_data, 'required_data')
        if any(field not in SUPPORTED_VARIABLES for field in required_data):
            fail(ValueError, 'required_data must use supported evaluator variables')
        object.__setattr__(self, 'requirement_id', requirement_id)
        object.__setattr__(self, 'svc_ids', svc_ids)
        object.__setattr__(self, 'required_data', required_data)
        for field_name in (
            'interpretation',
            'applicability_expression',
            'sufficiency_expression',
            'predicate_expression',
        ):
            object.__setattr__(
                self,
                field_name,
                _optional_string(getattr(self, field_name), field_name),
            )


@dataclass(frozen=True, slots=True)
class OpenSpecChangeEvidence:
    """Identify the prepared OpenSpec change and its verification scope."""

    change_id: str
    scope: str
    requirement_id: str
    revision: int
    svc_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        """Validate change traceability."""
        object.__setattr__(self, 'change_id', _artifact_id(self.change_id, 'change_id'))
        object.__setattr__(self, 'scope', required_string(self.scope, 'scope'))
        requirement_id, svc_ids = _required_traceability_ids(
            self.requirement_id,
            self.svc_ids,
        )
        required_revision(self.revision)
        object.__setattr__(self, 'requirement_id', requirement_id)
        object.__setattr__(self, 'svc_ids', svc_ids)


@dataclass(frozen=True, slots=True)
class DecisionBasisEvidence:
    """Identify the decision basis linked to one requirement revision."""

    basis_id: str
    scope: str
    requirement_id: str
    revision: int
    svc_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        """Validate decision traceability."""
        object.__setattr__(self, 'basis_id', _artifact_id(self.basis_id, 'basis_id'))
        object.__setattr__(self, 'scope', required_string(self.scope, 'scope'))
        requirement_id, svc_ids = _required_traceability_ids(
            self.requirement_id,
            self.svc_ids,
        )
        required_revision(self.revision)
        object.__setattr__(self, 'requirement_id', requirement_id)
        object.__setattr__(self, 'svc_ids', svc_ids)


@dataclass(frozen=True, slots=True)
class PreparedCheckEvidence:
    """Record the preparation outcome for an exact change and requirement revision."""

    check_id: str
    change_id: str
    scope: str
    requirement_id: str
    revision: int
    svc_ids: tuple[str, ...]
    passed: bool
    expected_mismatch: bool = False

    def __post_init__(self) -> None:
        """Validate check evidence and traceability."""
        object.__setattr__(self, 'check_id', _artifact_id(self.check_id, 'check_id'))
        object.__setattr__(
            self,
            'change_id',
            _artifact_id(self.change_id, 'change_id'),
        )
        object.__setattr__(self, 'scope', required_string(self.scope, 'scope'))
        requirement_id, svc_ids = _required_traceability_ids(
            self.requirement_id,
            self.svc_ids,
        )
        required_revision(self.revision)
        if not isinstance(self.passed, bool):
            fail(TypeError, 'passed boolean required')
        if not isinstance(self.expected_mismatch, bool):
            fail(TypeError, 'expected mismatch boolean required')
        if self.passed and self.expected_mismatch:
            fail(ValueError, 'an expected mismatch is not a passing check')
        object.__setattr__(self, 'requirement_id', requirement_id)
        object.__setattr__(self, 'svc_ids', svc_ids)

    @property
    def prepared(self) -> bool:
        """Report whether a trusted check can inform implementation readiness."""
        return self.passed or self.expected_mismatch


@dataclass(frozen=True, slots=True)
class AtddVerificationResult:
    """Record one traceable ATDD execution result."""

    requirement_id: str
    svc_ids: tuple[str, ...]
    generated_set_revision: int
    verdict: Verdict
    diagnostics: tuple[str, ...] = ()
    evaluation: Evaluation | None = None

    def __post_init__(self) -> None:
        """Validate immutable result metadata."""
        _artifact_id(self.requirement_id, 'requirement_id')
        if self.evaluation is not None and not isinstance(self.evaluation, Evaluation):
            fail(TypeError, 'evaluation record required')
        required_revision(self.generated_set_revision)
        if not isinstance(self.verdict, Verdict):
            fail(TypeError, 'verdict required')
        object.__setattr__(
            self,
            'svc_ids',
            _validated_svc_ids(self.svc_ids),
        )
        object.__setattr__(
            self,
            'diagnostics',
            string_tuple(self.diagnostics, 'diagnostics', allow_empty=True),
        )


@dataclass(frozen=True, slots=True)
class AtddVerificationWrapper:
    """Evaluate one generated candidate through the existing CEL adapter."""

    requirement_id: str
    svc_ids: tuple[str, ...]
    generated_set_revision: int
    candidate: OracleCandidate
    supported_observation_shapes: tuple[str, ...] = _ALLOWED_OBSERVATION_SHAPES

    def __post_init__(self) -> None:
        """Validate wrapper traceability and supported observation shapes."""
        if not isinstance(self.candidate, OracleCandidate):
            fail(TypeError, 'candidate required')
        _artifact_id(self.requirement_id, 'requirement_id')
        required_revision(self.generated_set_revision)
        object.__setattr__(
            self,
            'svc_ids',
            _validated_svc_ids(self.svc_ids),
        )
        shapes = string_tuple(
            self.supported_observation_shapes,
            'supported_observation_shapes',
        )
        if any(shape not in _ALLOWED_OBSERVATION_SHAPES for shape in shapes):
            fail(ValueError, 'unsupported observation shape')
        object.__setattr__(self, 'supported_observation_shapes', shapes)

    @staticmethod
    def _normalize_observation(
        observation: Observation | Mapping[str, object],
        expected_exception: str | Mapping[str, object] | None,
    ) -> Observation:
        """Normalize a return or expected-exception observation."""
        if isinstance(observation, Observation):
            source: Mapping[str, object] = observation.to_dict()
        elif isinstance(observation, Mapping):
            source = observation
        else:
            fail(TypeError, 'observation object required')
        if expected_exception is not None:
            if isinstance(expected_exception, str):
                exception: object = expected_exception
            elif isinstance(expected_exception, Mapping):
                exception = dict(expected_exception)
            else:
                fail(TypeError, 'expected_exception string or object required')
            normalized_source = dict(source)
            normalized_source['exception'] = exception
            source = normalized_source
        return Observation.from_value(source)

    @Requirements('invariant-clarification:CORE_APP_0001.2')
    def verify(
        self,
        observation: Observation | Mapping[str, object],
        expected_exception: str | Mapping[str, object] | None = None,
    ) -> AtddVerificationResult:
        """Evaluate a target observation and preserve traceability.

        Args:
            observation: Return or expected-exception observation mapping.
            expected_exception: Optional exception value to add to observation.

        Returns:
            Traceable evaluation result, including errors as ``ERROR`` verdicts.

        Raises:
            None: Invalid observations are represented by ``ERROR`` results.
        """
        try:
            normalized = self._normalize_observation(observation, expected_exception)
        except (TypeError, ValueError) as error:
            return AtddVerificationResult(
                requirement_id=self.requirement_id,
                svc_ids=self.svc_ids,
                generated_set_revision=self.generated_set_revision,
                verdict=Verdict.ERROR,
                diagnostics=(str(error),),
            )
        shape = (
            'observation-error'
            if 'observation_error' in normalized.value
            else ('expected-exception' if 'exception' in normalized.value else 'return')
        )
        if shape not in self.supported_observation_shapes:
            return AtddVerificationResult(
                requirement_id=self.requirement_id,
                svc_ids=self.svc_ids,
                generated_set_revision=self.generated_set_revision,
                verdict=Verdict.ERROR,
                diagnostics=(f'unsupported observation shape: {shape}',),
            )
        if shape == 'observation-error':
            return AtddVerificationResult(
                requirement_id=self.requirement_id,
                svc_ids=self.svc_ids,
                generated_set_revision=self.generated_set_revision,
                verdict=Verdict.ERROR,
                diagnostics=('observation-error: invalid observation',),
            )
        evaluation = evaluate_candidate(self.candidate, normalized)
        return AtddVerificationResult(
            requirement_id=self.requirement_id,
            svc_ids=self.svc_ids,
            generated_set_revision=self.generated_set_revision,
            verdict=evaluation.verdict,
            diagnostics=evaluation.diagnostics,
            evaluation=evaluation,
        )


@dataclass(frozen=True, slots=True)
class GeneratedVerificationSet:
    """Contain the immutable property, candidate, and ATDD wrapper artifacts."""

    requirement_id: str
    requirement_revision: RequirementRevision
    revision: int
    property: Property | None
    candidate: OracleCandidate | None
    wrapper: AtddVerificationWrapper | None
    svc_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        """Validate set-level traceability and nested record types."""
        _artifact_id(self.requirement_id, 'requirement_id')
        if not isinstance(self.requirement_revision, RequirementRevision):
            fail(TypeError, 'requirement revision required')
        if self.property is not None and not isinstance(
            self.property,
            Property,
        ):
            fail(TypeError, 'property record required')
        if self.candidate is not None and not isinstance(
            self.candidate,
            OracleCandidate,
        ):
            fail(TypeError, 'candidate record required')
        if self.wrapper is not None and not isinstance(
            self.wrapper,
            AtddVerificationWrapper,
        ):
            fail(TypeError, 'wrapper record required')
        required_revision(self.revision)
        object.__setattr__(
            self,
            'svc_ids',
            _validated_svc_ids(self.svc_ids, allow_empty=True),
        )


@dataclass(frozen=True, slots=True)
class ReadinessDiagnostic:
    """Explain one missing or technically invalid verification-set element."""

    code: str
    message: str

    def __post_init__(self) -> None:
        """Validate diagnostic fields."""
        required_string(self.code, 'code')
        required_string(self.message, 'message')


@dataclass(frozen=True, slots=True)
class ReadinessResult:
    """Record whether a generated set can advance to implementation."""

    ready: bool
    diagnostics: tuple[ReadinessDiagnostic, ...] = ()

    def __post_init__(self) -> None:
        """Normalize readiness diagnostics."""
        if not isinstance(self.ready, bool):
            fail(TypeError, 'ready boolean required')
        if not isinstance(self.diagnostics, (list, tuple)):
            fail(TypeError, 'diagnostics sequence required')
        if not all(
            isinstance(entry, ReadinessDiagnostic) for entry in self.diagnostics
        ):
            fail(TypeError, 'readiness diagnostics required')
        diagnostics = tuple(self.diagnostics)
        if self.ready != (not diagnostics):
            fail(ValueError, 'ready must equal not diagnostics')
        object.__setattr__(self, 'diagnostics', diagnostics)


@dataclass(frozen=True, slots=True)
class ImplementationAuthorization:
    """Authorize a prepared OpenSpec change at G2."""

    level: str
    change: OpenSpecChangeEvidence
    requirement_revisions: tuple[RequirementRevision, ...]
    basis: DecisionBasisEvidence
    prepared_checks: tuple[PreparedCheckEvidence, ...]
    generated_set_revision: int

    @property
    def change_id(self) -> str:
        """Return the authorized OpenSpec change identifier."""
        return self.change.change_id

    @property
    def scope(self) -> str:
        """Return the authorized verification scope."""
        return self.change.scope

    def __post_init__(self) -> None:
        """Validate authorization bindings."""
        if self.level != 'G2':
            fail(ValueError, 'level must be G2')
        if not isinstance(self.change, OpenSpecChangeEvidence):
            fail(TypeError, 'change evidence required')
        if not isinstance(self.basis, DecisionBasisEvidence):
            fail(TypeError, 'basis evidence required')
        required_revision(self.generated_set_revision)
        revisions = tuple(self.requirement_revisions)
        if not revisions or not all(
            isinstance(revision, RequirementRevision) for revision in revisions
        ):
            fail(ValueError, 'requirement revisions required')
        checks = tuple(self.prepared_checks)
        if not checks or not all(
            isinstance(check, PreparedCheckEvidence) for check in checks
        ):
            fail(ValueError, 'prepared check evidence required')
        object.__setattr__(self, 'requirement_revisions', revisions)
        object.__setattr__(self, 'prepared_checks', checks)


@Requirements(
    'invariant-clarification:CORE_APP_0001.1',
    'invariant-clarification:CORE_APP_0001.2',
)
def generate_verification_set(
    requirement: RequirementRevision,
) -> GeneratedVerificationSet:
    """Generate a property and candidate from supplied CEL expressions.

    Args:
        requirement: Validated requirement revision and supplied expressions.

    Returns:
        Immutable verification set. Missing expressions leave candidate artifacts
        absent until the requirement is completed.

    Raises:
        TypeError: If ``requirement`` is not a requirement revision.
    """
    if not isinstance(requirement, RequirementRevision):
        fail(TypeError, 'requirement revision required')
    property_model = Property(
        property_id=f'{requirement.requirement_id}:property',
        revision=requirement.revision,
        description=requirement.description,
        scope=requirement.scope,
        required_data=requirement.required_data,
    )
    expressions = (
        requirement.applicability_expression,
        requirement.sufficiency_expression,
        requirement.predicate_expression,
    )
    candidate: OracleCandidate | None = None
    wrapper: AtddVerificationWrapper | None = None
    if all(isinstance(expression, str) and expression for expression in expressions):
        applicability_expression, sufficiency_expression, predicate_expression = cast(
            tuple[str, str, str],
            expressions,
        )
        candidate = OracleCandidate(
            candidate_id=f'{requirement.requirement_id}:candidate',
            interpretation=(
                requirement.interpretation or 'Generated verification candidate'
            ),
            property_revision=property_model.revision,
            scope=requirement.scope,
            required_data=requirement.required_data,
            applicability_expression=applicability_expression,
            sufficiency_expression=sufficiency_expression,
            predicate_expression=predicate_expression,
            status=CandidateStatus.ACTIVE,
        )
        wrapper = AtddVerificationWrapper(
            requirement_id=requirement.requirement_id,
            svc_ids=requirement.svc_ids,
            generated_set_revision=requirement.revision,
            candidate=candidate,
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


def _diagnostic(code: str, message: str) -> ReadinessDiagnostic:
    """Build a readiness diagnostic."""
    return ReadinessDiagnostic(code=code, message=message)


def _requirement_expression_diagnostics(
    verification_set: GeneratedVerificationSet,
) -> list[ReadinessDiagnostic]:
    """Collect missing or empty expressions from the requirement revision."""
    requirement = verification_set.requirement_revision
    if not isinstance(requirement, RequirementRevision):
        return []
    diagnostics: list[ReadinessDiagnostic] = []
    expressions = (
        ('applicability', requirement.applicability_expression),
        ('sufficiency', requirement.sufficiency_expression),
        ('predicate', requirement.predicate_expression),
    )
    for label, expression in expressions:
        if expression is None:
            diagnostics.append(
                _diagnostic(
                    'MISSING_EXPRESSION',
                    f'{label} expression required',
                ),
            )
        elif not isinstance(expression, str) or not expression:
            diagnostics.append(
                _diagnostic(
                    'EMPTY_EXPRESSION',
                    f'{label} expression must not be empty',
                ),
            )
    return diagnostics


def _structural_diagnostics(
    verification_set: GeneratedVerificationSet,
) -> list[ReadinessDiagnostic]:
    """Collect missing verification-set elements."""
    diagnostics: list[ReadinessDiagnostic] = []
    required_elements = (
        (
            not isinstance(
                verification_set.requirement_revision,
                RequirementRevision,
            ),
            'MISSING_REQUIREMENT_REVISION',
            'requirement revision required',
        ),
        (
            not verification_set.requirement_id,
            'MISSING_REQUIREMENT_ID',
            'requirement ID required',
        ),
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
    )
    diagnostics.extend(
        _diagnostic(code, message)
        for missing, code, message in required_elements
        if missing
    )
    invalid_elements = (
        (
            verification_set.property is not None
            and not isinstance(verification_set.property, Property),
            'INVALID_PROPERTY',
            'property record required',
        ),
        (
            verification_set.candidate is not None
            and not isinstance(verification_set.candidate, OracleCandidate),
            'INVALID_CANDIDATE',
            'candidate record required',
        ),
        (
            verification_set.wrapper is not None
            and not isinstance(verification_set.wrapper, AtddVerificationWrapper),
            'INVALID_WRAPPER',
            'ATDD wrapper record required',
        ),
    )
    diagnostics.extend(
        _diagnostic(code, message)
        for invalid, code, message in invalid_elements
        if invalid
    )
    return diagnostics


def _set_binding_diagnostics(
    verification_set: GeneratedVerificationSet,
) -> list[ReadinessDiagnostic]:
    """Collect set-level and requirement-record binding diagnostics."""
    requirement = verification_set.requirement_revision
    if not isinstance(requirement, RequirementRevision):
        return []
    bindings = (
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
    )
    return [
        _diagnostic(code, message) for mismatch, code, message in bindings if mismatch
    ]


def _property_binding_diagnostics(
    verification_set: GeneratedVerificationSet,
) -> list[ReadinessDiagnostic]:
    """Collect property bindings to the requirement revision."""
    requirement = verification_set.requirement_revision
    property_model = verification_set.property
    if not isinstance(requirement, RequirementRevision) or not isinstance(
        property_model,
        Property,
    ):
        return []
    bindings = (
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
    return [
        _diagnostic(code, message) for mismatch, code, message in bindings if mismatch
    ]


def _wrapper_binding_diagnostics(
    verification_set: GeneratedVerificationSet,
) -> list[ReadinessDiagnostic]:
    """Collect wrapper bindings to the generated set."""
    wrapper = verification_set.wrapper
    if not isinstance(wrapper, AtddVerificationWrapper):
        return []
    bindings = (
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
    return [
        _diagnostic(code, message) for mismatch, code, message in bindings if mismatch
    ]


def _expression_binding_diagnostics(
    verification_set: GeneratedVerificationSet,
) -> list[ReadinessDiagnostic]:
    """Collect requirement and candidate expression mismatches."""
    requirement = verification_set.requirement_revision
    candidate = verification_set.candidate
    if not isinstance(requirement, RequirementRevision) or not isinstance(
        candidate,
        OracleCandidate,
    ):
        return []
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
    return [
        _diagnostic(code, 'candidate expression must match requirement revision')
        for requirement_expression, candidate_expression, code in expressions
        if requirement_expression != candidate_expression
    ]


def _candidate_diagnostics(
    verification_set: GeneratedVerificationSet,
) -> list[ReadinessDiagnostic]:
    """Collect candidate and property consistency diagnostics."""
    property_model = verification_set.property
    candidate = verification_set.candidate
    if not isinstance(property_model, Property) or not isinstance(
        candidate,
        OracleCandidate,
    ):
        return []
    bindings = (
        (
            candidate.candidate_id != f'{verification_set.requirement_id}:candidate',
            'CANDIDATE_ID_MISMATCH',
            'candidate ID must bind to requirement ID',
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
    diagnostics = [
        _diagnostic(code, message) for mismatch, code, message in bindings if mismatch
    ]
    expressions = (
        candidate.applicability_expression,
        candidate.sufficiency_expression,
        candidate.predicate_expression,
    )
    if any(
        not isinstance(expression, str) or not expression for expression in expressions
    ):
        diagnostics.append(
            _diagnostic('EMPTY_EXPRESSION', 'CEL expressions required'),
        )
    return diagnostics


def _wrapper_diagnostics(
    verification_set: GeneratedVerificationSet,
) -> list[ReadinessDiagnostic]:
    """Collect wrapper shape and CEL diagnostics."""
    wrapper = verification_set.wrapper
    if not isinstance(wrapper, AtddVerificationWrapper):
        return []
    diagnostics = _wrapper_binding_diagnostics(verification_set)
    if not isinstance(wrapper.candidate, OracleCandidate):
        diagnostics.append(
            _diagnostic(
                'INVALID_WRAPPER_CANDIDATE',
                'wrapper candidate record required',
            ),
        )
        return diagnostics
    if not set(_ALLOWED_OBSERVATION_SHAPES).issubset(
        wrapper.supported_observation_shapes,
    ):
        diagnostics.append(
            _diagnostic(
                'UNSUPPORTED_OBSERVATION_SHAPE',
                'wrapper does not support all observation shapes',
            ),
        )
    compile_errors = validate_candidate_expressions(wrapper.candidate)
    diagnostics.extend(
        _diagnostic('TECHNICAL_ORACLE_ERROR', message) for message in compile_errors
    )
    return diagnostics


def _set_diagnostics(
    verification_set: GeneratedVerificationSet,
) -> list[ReadinessDiagnostic]:
    """Collect structural and technical readiness diagnostics."""
    diagnostics = _requirement_expression_diagnostics(verification_set)
    diagnostics.extend(_structural_diagnostics(verification_set))
    diagnostics.extend(_set_binding_diagnostics(verification_set))
    diagnostics.extend(_property_binding_diagnostics(verification_set))
    diagnostics.extend(_candidate_diagnostics(verification_set))
    diagnostics.extend(_expression_binding_diagnostics(verification_set))
    diagnostics.extend(_wrapper_diagnostics(verification_set))
    return diagnostics


def _authorization_revisions(  # noqa: C901, WPS211
    *,
    change: OpenSpecChangeEvidence,
    basis: DecisionBasisEvidence,
    requirement_revisions: Sequence[RequirementRevision],
    prepared_checks: Sequence[PreparedCheckEvidence],
    verification_set: GeneratedVerificationSet,
) -> tuple[RequirementRevision, ...]:
    """Validate authorization evidence and exact revision bindings."""
    if not isinstance(change, OpenSpecChangeEvidence):
        fail(TypeError, 'change evidence required')
    if not isinstance(basis, DecisionBasisEvidence):
        fail(TypeError, 'basis evidence required')
    if not isinstance(prepared_checks, (list, tuple)):
        fail(TypeError, 'prepared check evidence sequence required')
    checks = tuple(prepared_checks)
    if not checks:
        fail(ValueError, 'readiness requires prepared checks')
    if any(not isinstance(check, PreparedCheckEvidence) for check in checks):
        fail(TypeError, 'prepared check evidence required')
    revisions = tuple(requirement_revisions)
    if revisions != (verification_set.requirement_revision,):
        fail(ValueError, 'authorization requires exact verification revision')
    requirement = verification_set.requirement_revision
    expected = (requirement.requirement_id, requirement.revision, requirement.svc_ids)
    evidence = (
        (change.requirement_id, change.revision, change.svc_ids),
        (basis.requirement_id, basis.revision, basis.svc_ids),
    )
    if any(item != expected for item in evidence):
        fail(ValueError, 'evidence requirement traceability does not match')
    if change.scope != requirement.scope or basis.scope != requirement.scope:
        fail(ValueError, 'authorization scope does not match verification set')
    for check in checks:
        if not check.prepared:
            fail(ValueError, 'check is not technically prepared')
        if (
            check.change_id != change.change_id
            or check.scope != requirement.scope
            or (check.requirement_id, check.revision, check.svc_ids) != expected
        ):
            fail(ValueError, 'prepared check evidence does not match scope')
    if (
        verification_set.property is None
        or verification_set.property.scope != change.scope
    ):
        fail(ValueError, 'authorization scope does not match verification set')
    return revisions


@Requirements('invariant-clarification:CORE_APP_0001.3')
def assess_readiness(verification_set: GeneratedVerificationSet) -> ReadinessResult:
    """Check completeness and technical readiness without authorization.

    Args:
        verification_set: Generated property, candidate, and wrapper records.

    Returns:
        A readiness result whose flag matches whether diagnostics are absent.

    Raises:
        TypeError: If ``verification_set`` is not a generated set.
    """
    if not isinstance(verification_set, GeneratedVerificationSet):
        fail(TypeError, 'verification set required')
    diagnostics = _set_diagnostics(verification_set)
    return ReadinessResult(ready=not diagnostics, diagnostics=tuple(diagnostics))


@Requirements('invariant-clarification:CORE_APP_0001.4')
def authorize_implementation(  # noqa: WPS211
    *,
    change: OpenSpecChangeEvidence,
    basis: DecisionBasisEvidence,
    requirement_revisions: Sequence[RequirementRevision],
    prepared_checks: Sequence[PreparedCheckEvidence],
    verification_set: GeneratedVerificationSet,
) -> ImplementationAuthorization:
    """Create G2 authorization from traceable preparation evidence.

    Args:
        change: Prepared OpenSpec change evidence.
        basis: Decision basis evidence for the same requirement revision.
        requirement_revisions: Exactly the revision represented by the set.
        prepared_checks: Technically prepared checks bound to the change and revision.
        verification_set: Generated verification set to authorize.

    Returns:
        Immutable G2 authorization.

    Raises:
        TypeError: If an evidence record has an invalid type.
        ValueError: If readiness, scope, traceability, or checks fail.
    """
    readiness = assess_readiness(verification_set)
    if not readiness.ready:
        fail(ValueError, 'readiness must pass before authorization')
    revisions = _authorization_revisions(
        change=change,
        basis=basis,
        requirement_revisions=requirement_revisions,
        prepared_checks=prepared_checks,
        verification_set=verification_set,
    )
    return ImplementationAuthorization(
        level='G2',
        change=change,
        requirement_revisions=revisions,
        basis=basis,
        prepared_checks=tuple(prepared_checks),
        generated_set_revision=verification_set.revision,
    )
