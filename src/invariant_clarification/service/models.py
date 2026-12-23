"""Validated request and response models for the local application boundary."""

from collections.abc import Mapping
from enum import StrEnum
from typing import Annotated, Literal, Self

import pydantic

from invariant_clarification.domain.enums import (
    CandidateStatus,
    ClarificationAnswer,
    PropertyStatus,
    Verdict,
)

type EvidenceMode = Literal['demo', 'native']


def _wire_enum(enum_type: type[StrEnum]) -> pydantic.BeforeValidator:
    """Convert only the JSON string spelling before strict enum validation."""
    return pydantic.BeforeValidator(
        lambda raw: enum_type(raw) if isinstance(raw, str) else raw
    )


class _BoundaryModel(pydantic.BaseModel):
    """Keep local requests and responses strict and reject unknown fields."""

    model_config = pydantic.ConfigDict(extra='forbid', strict=True)


class PropertyResponse(_BoundaryModel):
    """Expose one versioned property."""

    property_id: pydantic.StrictStr
    revision: pydantic.StrictInt
    description: pydantic.StrictStr
    scope: pydantic.StrictStr
    required_data: list[pydantic.StrictStr]
    status: Annotated[PropertyStatus, _wire_enum(PropertyStatus)]


class CandidateResponse(_BoundaryModel):
    """Expose one oracle candidate."""

    candidate_id: pydantic.StrictStr
    interpretation: pydantic.StrictStr
    property_revision: pydantic.StrictInt
    scope: pydantic.StrictStr
    required_data: list[pydantic.StrictStr]
    applicability_expression: pydantic.StrictStr
    sufficiency_expression: pydantic.StrictStr
    predicate_expression: pydantic.StrictStr
    status: Annotated[CandidateStatus, _wire_enum(CandidateStatus)]
    property_id: pydantic.StrictStr | None = pydantic.Field(
        default=None,
        exclude_if=lambda property_id: property_id is None,
    )


class ObservationResponse(pydantic.RootModel[dict[str, pydantic.JsonValue]]):
    """Expose one JSON observation object."""

    root: dict[str, pydantic.JsonValue]


class EvaluationResponse(_BoundaryModel):
    """Expose one candidate evaluation."""

    candidate_id: pydantic.StrictStr
    verdict: Annotated[Verdict, _wire_enum(Verdict)]
    diagnostics: list[pydantic.StrictStr]
    applicable: pydantic.StrictBool | None
    sufficient: pydantic.StrictBool | None


class QuestionResponse(_BoundaryModel):
    """Expose one clarification question."""

    question_id: pydantic.StrictStr
    observation: ObservationResponse
    evaluations: list[EvaluationResponse]
    score: pydantic.StrictInt
    open: pydantic.StrictBool


class EvaluatedObservationResponse(_BoundaryModel):
    """Expose one evaluated observation."""

    observation: ObservationResponse
    evaluations: list[EvaluationResponse]
    score: pydantic.StrictInt


class DecisionResponse(_BoundaryModel):
    """Expose one recorded clarification decision."""

    question_id: pydantic.StrictStr
    answer: Annotated[ClarificationAnswer, _wire_enum(ClarificationAnswer)]
    source: pydantic.StrictStr
    basis: pydantic.StrictStr
    excluded_candidate_ids: list[pydantic.StrictStr]
    proposed_candidate_id: pydantic.StrictStr | None = pydantic.Field(
        default=None,
        exclude_if=lambda candidate_id: candidate_id is None,
    )
    property_spec: PropertyResponse | None = pydantic.Field(
        default=None,
        exclude_if=lambda property_spec: property_spec is None,
    )
    conflicting_question_id: pydantic.StrictStr | None = pydantic.Field(
        default=None,
        exclude_if=lambda question_id: question_id is None,
    )


class ApprovedRuleResponse(_BoundaryModel):
    """Expose one approved rule artifact."""

    candidate_id: pydantic.StrictStr
    rule: pydantic.StrictStr
    property_revision: pydantic.StrictInt
    scope: pydantic.StrictStr
    source: pydantic.StrictStr
    basis: pydantic.StrictStr
    question_id: pydantic.StrictStr
    observation: ObservationResponse


class ReadinessDiagnosticResponse(_BoundaryModel):
    """Describe one readiness blocker."""

    code: pydantic.StrictStr
    message: pydantic.StrictStr


class ReadinessResponse(_BoundaryModel):
    """Report whether the project can advance."""

    ready: pydantic.StrictBool
    evidence_mode: EvidenceMode
    diagnostics: list[ReadinessDiagnosticResponse] = pydantic.Field(
        default_factory=list
    )


class RequirementResponse(_BoundaryModel):
    """Expose one traceable requirement revision."""

    requirement_id: pydantic.StrictStr
    revision: pydantic.StrictInt
    description: pydantic.StrictStr
    scope: pydantic.StrictStr
    required_data: list[pydantic.StrictStr]
    svc_ids: list[pydantic.StrictStr]
    interpretation: pydantic.StrictStr | None
    applicability_expression: pydantic.StrictStr | None
    sufficiency_expression: pydantic.StrictStr | None
    predicate_expression: pydantic.StrictStr | None


class WrapperResponse(_BoundaryModel):
    """Expose the generated ATDD wrapper."""

    requirement_id: pydantic.StrictStr
    svc_ids: list[pydantic.StrictStr]
    generated_set_revision: pydantic.StrictInt
    candidate: CandidateResponse
    supported_observation_shapes: list[pydantic.StrictStr]


class VerificationResponse(_BoundaryModel):
    """Expose the generated verification set."""

    requirement_id: pydantic.StrictStr
    requirement_revision: RequirementResponse
    revision: pydantic.StrictInt
    property: PropertyResponse | None
    candidate: CandidateResponse | None
    wrapper: WrapperResponse | None
    svc_ids: list[pydantic.StrictStr]


class ChangeEvidenceResponse(_BoundaryModel):
    """Expose OpenSpec change evidence."""

    change_id: pydantic.StrictStr
    scope: pydantic.StrictStr
    requirement_id: pydantic.StrictStr
    revision: pydantic.StrictInt
    svc_ids: list[pydantic.StrictStr]


class BasisEvidenceResponse(_BoundaryModel):
    """Expose decision basis evidence."""

    basis_id: pydantic.StrictStr
    scope: pydantic.StrictStr
    requirement_id: pydantic.StrictStr
    revision: pydantic.StrictInt
    svc_ids: list[pydantic.StrictStr]


class _PreparedCheckFields(_BoundaryModel):
    """Fields shared by demo requests and prepared-check responses."""

    check_id: pydantic.StrictStr
    change_id: pydantic.StrictStr
    scope: pydantic.StrictStr
    requirement_id: pydantic.StrictStr
    revision: pydantic.StrictInt
    svc_ids: list[pydantic.StrictStr]


class DemoPreparedCheckRequest(_PreparedCheckFields):
    """Accept an external demo check without trusted native outcome fields."""

    passed: pydantic.StrictBool

    @classmethod
    def parse_entry(cls, source: Mapping[str, object]) -> Self:
        """Validate local input without exposing rejected values to other clients."""
        try:
            return cls.model_validate(source)
        except pydantic.ValidationError as error:
            location = error.errors(include_input=False)[0]['loc']
            field = location[0] if location else None
            name = field if field in cls.model_fields else 'fields'
            message = f'invalid prepared check {name}'
            raise TypeError(message) from None


class PassingPreparedCheckResponse(_PreparedCheckFields):
    """Expose a passing prepared check."""

    passed: Literal[True]


class ExpectedMismatchCheckResponse(_PreparedCheckFields):
    """Expose a prepared check that did not pass on the target baseline."""

    passed: Literal[False]
    expected_mismatch: Literal[True]


class AuthorizationResponse(_BoundaryModel):
    """Expose validated implementation authorization."""

    level: pydantic.StrictStr
    evidence_mode: EvidenceMode
    change: ChangeEvidenceResponse
    requirement_revisions: list[RequirementResponse]
    basis: BasisEvidenceResponse
    prepared_checks: list[ExpectedMismatchCheckResponse | PassingPreparedCheckResponse]
    generated_set_revision: pydantic.StrictInt


class ArtifactResultResponse(_BoundaryModel):
    """Expose one persisted artifact result."""

    artifact_id: pydantic.StrictStr
    revision_id: pydantic.StrictStr
    kind: pydantic.StrictStr
    project_id: pydantic.StrictStr
    session_id: pydantic.StrictStr
    source_verification_set_revision: pydantic.StrictInt
    status: pydantic.StrictStr
    revision: pydantic.StrictInt
    payload: dict[str, pydantic.JsonValue]
    commit_id: pydantic.StrictStr | None = None
    changed_paths: list[pydantic.StrictStr] = pydantic.Field(default_factory=list)
    artifact: (
        VerificationResponse
        | AuthorizationResponse
        | ApprovedRuleResponse
        | ChangeEvidenceResponse
        | BasisEvidenceResponse
        | RequirementResponse
        | None
    )


class StateResponse(_BoundaryModel):
    """Expose the complete JSON-safe project and session state."""

    project_id: pydantic.StrictStr
    session_id: pydantic.StrictStr
    project_revision: pydantic.StrictInt = pydantic.Field(
        description='Alias of session_revision.'
    )
    session_revision: pydantic.StrictInt
    artifact_revision: pydantic.StrictInt = pydantic.Field(
        description=(
            'Alias of session_revision. For an individual artifact revision, '
            'use artifact_results[].revision.'
        ),
    )
    property_spec: PropertyResponse
    candidates: list[CandidateResponse]
    current_question: QuestionResponse | None
    observations: list[EvaluatedObservationResponse] = pydantic.Field(
        description='Alias of evaluated_observations; contains evaluated records.',
    )
    evaluated_observations: list[EvaluatedObservationResponse]
    decisions: list[DecisionResponse]
    readiness: ReadinessResponse
    artifact_results: list[ArtifactResultResponse]
    source_references: list[pydantic.StrictStr]
    verification_set: VerificationResponse
    authorization: AuthorizationResponse | None = None
