"""Pydantic response models for the local application boundary."""
# flake8: noqa: WPS202

from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    RootModel,
    StrictBool,
    StrictInt,
    StrictStr,
)


class _ResponseModel(BaseModel):
    """Apply strict validation to every response record."""

    model_config = ConfigDict(extra='forbid', strict=True)


class PropertyResponse(_ResponseModel):
    """Expose one versioned property."""

    property_id: StrictStr
    revision: StrictInt
    description: StrictStr
    scope: StrictStr
    required_data: list[StrictStr]
    status: StrictStr


class CandidateResponse(_ResponseModel):
    """Expose one oracle candidate."""

    candidate_id: StrictStr
    interpretation: StrictStr
    property_revision: StrictInt
    scope: StrictStr
    required_data: list[StrictStr]
    applicability_expression: StrictStr
    sufficiency_expression: StrictStr
    predicate_expression: StrictStr
    status: StrictStr


class ObservationResponse(RootModel[dict[str, JsonValue]]):
    """Expose one JSON observation object."""

    root: dict[str, JsonValue]


class EvaluationResponse(_ResponseModel):
    """Expose one candidate evaluation."""

    candidate_id: StrictStr
    verdict: StrictStr
    diagnostics: list[StrictStr]
    applicable: StrictBool | None
    sufficient: StrictBool | None


class QuestionResponse(_ResponseModel):
    """Expose one clarification question."""

    question_id: StrictStr
    observation: ObservationResponse
    evaluations: list[EvaluationResponse]
    score: StrictInt
    open: StrictBool


class EvaluatedObservationResponse(_ResponseModel):
    """Expose one evaluated observation."""

    observation: ObservationResponse
    evaluations: list[EvaluationResponse]
    score: StrictInt


class DecisionResponse(_ResponseModel):
    """Expose one recorded clarification decision."""

    question_id: StrictStr
    answer: StrictStr
    source: StrictStr
    basis: StrictStr
    excluded_candidate_ids: list[StrictStr]


class ApprovedRuleResponse(_ResponseModel):
    """Expose one approved rule artifact."""

    candidate_id: StrictStr
    rule: StrictStr
    property_revision: StrictInt
    scope: StrictStr
    source: StrictStr
    basis: StrictStr
    question_id: StrictStr
    observation: ObservationResponse


class ReadinessDiagnosticResponse(_ResponseModel):
    """Describe one readiness blocker."""

    code: StrictStr
    message: StrictStr


class ReadinessResponse(_ResponseModel):
    """Report whether the project can advance."""

    ready: StrictBool
    diagnostics: list[ReadinessDiagnosticResponse] = Field(default_factory=list)


class RequirementResponse(_ResponseModel):
    """Expose one traceable requirement revision."""

    requirement_id: StrictStr
    revision: StrictInt
    description: StrictStr
    scope: StrictStr
    required_data: list[StrictStr]
    svc_ids: list[StrictStr]
    interpretation: StrictStr | None
    applicability_expression: StrictStr | None
    sufficiency_expression: StrictStr | None
    predicate_expression: StrictStr | None


class WrapperResponse(_ResponseModel):
    """Expose the generated ATDD wrapper."""

    requirement_id: StrictStr
    svc_ids: list[StrictStr]
    generated_set_revision: StrictInt
    candidate: CandidateResponse
    supported_observation_shapes: list[StrictStr]


class VerificationResponse(_ResponseModel):
    """Expose the generated verification set."""

    requirement_id: StrictStr
    requirement_revision: RequirementResponse
    revision: StrictInt
    property: PropertyResponse | None
    candidate: CandidateResponse | None
    wrapper: WrapperResponse | None
    svc_ids: list[StrictStr]


class ChangeEvidenceResponse(_ResponseModel):
    """Expose OpenSpec change evidence."""

    change_id: StrictStr
    scope: StrictStr
    requirement_id: StrictStr
    revision: StrictInt
    svc_ids: list[StrictStr]


class BasisEvidenceResponse(_ResponseModel):
    """Expose decision basis evidence."""

    basis_id: StrictStr
    scope: StrictStr
    requirement_id: StrictStr
    revision: StrictInt
    svc_ids: list[StrictStr]


class _PreparedCheckFields(_ResponseModel):
    """Fields shared by both preparation outcomes."""

    check_id: StrictStr
    change_id: StrictStr
    scope: StrictStr
    requirement_id: StrictStr
    revision: StrictInt
    svc_ids: list[StrictStr]


class PreparedCheckResponse(_PreparedCheckFields):
    """Expose the legacy passing-check shape."""

    passed: Literal[True]


class ExpectedMismatchCheckResponse(_PreparedCheckFields):
    """Expose a prepared check that did not pass on the target baseline."""

    passed: Literal[False]
    expected_mismatch: Literal[True]


class AuthorizationResponse(_ResponseModel):
    """Expose validated G2 implementation authorization."""

    level: StrictStr
    change: ChangeEvidenceResponse
    requirement_revisions: list[RequirementResponse]
    basis: BasisEvidenceResponse
    prepared_checks: list[ExpectedMismatchCheckResponse | PreparedCheckResponse]
    generated_set_revision: StrictInt


class ArtifactResultResponse(_ResponseModel):
    """Expose one persisted artifact result."""

    artifact_id: StrictStr
    revision_id: StrictStr
    kind: StrictStr
    project_id: StrictStr
    session_id: StrictStr
    source_verification_set_revision: StrictInt
    status: StrictStr
    revision: StrictInt
    payload: dict[str, JsonValue]
    commit_id: StrictStr | None = None
    changed_paths: list[StrictStr] = Field(default_factory=list)
    artifact: (
        VerificationResponse
        | AuthorizationResponse
        | ApprovedRuleResponse
        | ChangeEvidenceResponse
        | BasisEvidenceResponse
        | RequirementResponse
        | None
    )


class StateResponse(_ResponseModel):
    """Expose the complete JSON-safe project and session state."""

    project_id: StrictStr
    session_id: StrictStr
    project_revision: StrictInt
    session_revision: StrictInt
    artifact_revision: StrictInt
    property_spec: PropertyResponse
    candidates: list[CandidateResponse]
    current_question: QuestionResponse | None
    observations: list[EvaluatedObservationResponse]
    evaluated_observations: list[EvaluatedObservationResponse]
    decisions: list[DecisionResponse]
    readiness: ReadinessResponse
    artifact_results: list[ArtifactResultResponse]
    source_references: list[StrictStr]
    verification_set: VerificationResponse
    authorization: AuthorizationResponse | None = None
