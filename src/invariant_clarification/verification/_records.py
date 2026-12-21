"""Validated requirement revisions, readiness results, and G2 evidence."""

from __future__ import annotations

from dataclasses import dataclass

from invariant_clarification.domain import _traceability as traceability
from invariant_clarification.domain.errors import fail
from invariant_clarification.domain.observation import SUPPORTED_VARIABLES
from invariant_clarification.domain.validation import (
    required_revision,
    required_string,
    string_tuple,
)

_CHANGE_ID = 'change_id'


@dataclass(frozen=True, slots=True)
class RequirementRevision:
    """Describe one accepted, versioned requirement input.

    Description is not interpreted by the generator. Without user-supplied
    CEL expressions the revision produces a property, not an invented predicate.
    Required data names must be supported by the observation evaluator.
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
        requirement_id, svc_ids = traceability.required_traceability_ids(
            self.requirement_id,
            self.svc_ids,
        )
        required_revision(self.revision)
        required_string(self.description, 'description')
        required_string(self.scope, traceability.SCOPE)
        required_data = string_tuple(self.required_data, 'required_data')
        if any(field not in SUPPORTED_VARIABLES for field in required_data):
            fail(ValueError, 'required_data must use supported evaluator variables')
        object.__setattr__(self, traceability.REQUIREMENT_ID, requirement_id)
        object.__setattr__(self, traceability.SVC_IDS, svc_ids)
        object.__setattr__(self, 'required_data', required_data)
        self._validate_optional_strings()

    def _validate_optional_strings(self) -> None:
        for field in (
            'interpretation',
            'applicability_expression',
            'sufficiency_expression',
            'predicate_expression',
        ):
            field_value = getattr(self, field)
            if field_value is not None and not isinstance(field_value, str):
                fail(TypeError, f'{field} string or None required')


@dataclass(frozen=True, slots=True)
class OpenSpecChangeEvidence:
    """Identify the prepared OpenSpec change and its verification scope."""

    change_id: str
    scope: str
    requirement_id: str
    revision: int
    svc_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        object.__setattr__(
            self, _CHANGE_ID, traceability.artifact_id(self.change_id, _CHANGE_ID)
        )
        traceability.normalize_evidence_binding(self)


@dataclass(frozen=True, slots=True)
class DecisionBasisEvidence:
    """Identify the decision basis linked to one requirement revision."""

    basis_id: str
    scope: str
    requirement_id: str
    revision: int
    svc_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        object.__setattr__(
            self, 'basis_id', traceability.artifact_id(self.basis_id, 'basis_id')
        )
        traceability.normalize_evidence_binding(self)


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
        object.__setattr__(
            self, 'check_id', traceability.artifact_id(self.check_id, 'check_id')
        )
        object.__setattr__(
            self, _CHANGE_ID, traceability.artifact_id(self.change_id, _CHANGE_ID)
        )
        traceability.normalize_evidence_binding(self)
        if not isinstance(self.passed, bool):
            fail(TypeError, 'passed boolean required')
        if not isinstance(self.expected_mismatch, bool):
            fail(TypeError, 'expected mismatch boolean required')
        if self.passed and self.expected_mismatch:
            fail(ValueError, 'an expected mismatch is not a passing check')

    @property
    def prepared(self) -> bool:
        """Count both passing checks and confirmed expected mismatches as prepared."""
        return self.passed or self.expected_mismatch


@dataclass(frozen=True, slots=True)
class ReadinessDiagnostic:
    """Explain one missing or technically invalid verification-set element."""

    code: str
    message: str

    def __post_init__(self) -> None:
        required_string(self.code, 'code')
        required_string(self.message, 'message')


@dataclass(frozen=True, slots=True)
class ReadinessResult:
    """Record readiness, which requires an empty diagnostic list."""

    ready: bool
    diagnostics: tuple[ReadinessDiagnostic, ...] = ()

    def __post_init__(self) -> None:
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
    """Bind prepared check outcomes to one requirement revision and OpenSpec change."""

    level: str
    change: OpenSpecChangeEvidence
    requirement_revisions: tuple[RequirementRevision, ...]
    basis: DecisionBasisEvidence
    prepared_checks: tuple[PreparedCheckEvidence, ...]
    generated_set_revision: int

    def __post_init__(self) -> None:
        if self.level != 'G2':
            fail(ValueError, 'level must be G2')
        if not isinstance(self.change, OpenSpecChangeEvidence):
            fail(TypeError, 'change evidence required')
        if not isinstance(self.basis, DecisionBasisEvidence):
            fail(TypeError, 'basis evidence required')
        required_revision(self.generated_set_revision)
        self._normalize_evidence()

    @property
    def change_id(self) -> str:
        """Identify the OpenSpec change covered by this authorization."""
        return self.change.change_id

    @property
    def scope(self) -> str:
        """Limit authorization to the prepared change's verification scope."""
        return self.change.scope

    def _normalize_evidence(self) -> None:
        revisions = tuple(self.requirement_revisions)
        if not revisions or not all(
            isinstance(revision, RequirementRevision) for revision in revisions
        ):
            fail(ValueError, 'requirement revisions required')
        requirement = revisions[0]
        if len(revisions) != 1 or requirement.revision != self.generated_set_revision:
            fail(ValueError, 'authorization requires exact verification revision')
        checks = tuple(self.prepared_checks)
        if not checks or not all(
            isinstance(check, PreparedCheckEvidence) for check in checks
        ):
            fail(ValueError, 'prepared check evidence required')
        self._validate_bindings(requirement, checks)
        object.__setattr__(self, 'requirement_revisions', revisions)
        object.__setattr__(self, 'prepared_checks', checks)

    def _validate_bindings(
        self,
        requirement: RequirementRevision,
        checks: tuple[PreparedCheckEvidence, ...],
    ) -> None:
        change = self.change
        basis = self.basis
        expected = traceability.revision_binding(requirement)
        if any(
            traceability.revision_binding(record) != expected
            for record in (change, basis)
        ):
            fail(ValueError, 'evidence requirement traceability does not match')
        if change.scope != requirement.scope or basis.scope != requirement.scope:
            fail(ValueError, 'authorization scope does not match verification set')
        self._validate_checks(checks, expected)

    def _validate_checks(
        self,
        checks: tuple[PreparedCheckEvidence, ...],
        expected: traceability.RevisionBinding,
    ) -> None:
        change = self.change
        for check in checks:
            if not check.prepared:
                fail(ValueError, 'check is not technically prepared')
            if (
                check.change_id != change.change_id
                or check.scope != change.scope
                or traceability.revision_binding(check) != expected
            ):
                fail(ValueError, 'prepared check evidence does not match scope')
