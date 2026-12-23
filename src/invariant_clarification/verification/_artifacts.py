"""Generated artifacts and the ATDD observation adapter."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from reqstool_python_decorators.decorators.decorators import Requirements

from invariant_clarification.domain import _traceability as traceability
from invariant_clarification.domain import candidates, validation
from invariant_clarification.domain.enums import Verdict
from invariant_clarification.domain.errors import fail
from invariant_clarification.domain.evaluation import Evaluation
from invariant_clarification.domain.observation import Observation
from invariant_clarification.oracle.evaluator import evaluate_candidate
from invariant_clarification.verification._records import RequirementRevision

ALLOWED_OBSERVATION_SHAPES = ('return', 'expected-exception', 'observation-error')
_OBSERVATION_ERROR = 'observation-error'


def _observation_shape(observation: Observation) -> str:
    if 'observation_error' in observation.value:
        return _OBSERVATION_ERROR
    if 'exception' in observation.value:
        return 'expected-exception'
    return 'return'


def _normalize_observation(
    observation: Observation | Mapping[str, object],
    exception_override: str | Mapping[str, object] | None,
) -> Observation:
    if exception_override is None and isinstance(observation, Observation):
        return observation
    source = observation.value if isinstance(observation, Observation) else observation
    if not isinstance(source, Mapping):
        fail(TypeError, 'observation object required')
    if exception_override is None:
        return Observation.from_value(source)
    if not isinstance(exception_override, (str, Mapping)):
        fail(TypeError, 'expected_exception string or object required')
    return Observation.from_value({**source, 'exception': exception_override})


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
        traceability.artifact_id(self.requirement_id, traceability.REQUIREMENT_ID)
        if self.evaluation is not None and not isinstance(self.evaluation, Evaluation):
            fail(TypeError, 'evaluation record required')
        validation.required_revision(self.generated_set_revision)
        if not isinstance(self.verdict, Verdict):
            fail(TypeError, 'verdict required')
        object.__setattr__(
            self,
            traceability.SVC_IDS,
            traceability.validated_svc_ids(self.svc_ids),
        )
        object.__setattr__(
            self,
            'diagnostics',
            validation.string_tuple(self.diagnostics, 'diagnostics', allow_empty=True),
        )


@dataclass(frozen=True, slots=True)
class AtddVerificationWrapper:
    """Evaluate one generated candidate through the existing CEL adapter."""

    requirement_id: str
    svc_ids: tuple[str, ...]
    generated_set_revision: int
    candidate: candidates.OracleCandidate
    supported_observation_shapes: tuple[str, ...] = ALLOWED_OBSERVATION_SHAPES

    def __post_init__(self) -> None:
        if not isinstance(self.candidate, candidates.OracleCandidate):
            fail(TypeError, 'candidate required')
        traceability.artifact_id(self.requirement_id, traceability.REQUIREMENT_ID)
        validation.required_revision(self.generated_set_revision)
        object.__setattr__(
            self,
            traceability.SVC_IDS,
            traceability.validated_svc_ids(self.svc_ids),
        )
        shape_field = 'supported_observation_shapes'
        shapes = validation.string_tuple(self.supported_observation_shapes, shape_field)
        if any(shape not in ALLOWED_OBSERVATION_SHAPES for shape in shapes):
            fail(ValueError, 'unsupported observation shape')
        object.__setattr__(self, shape_field, shapes)

    @Requirements(
        'invariant-clarification:CORE_APP_0001.2',
        'invariant-clarification:CORE_APP_0002.1',
    )
    def verify(
        self,
        observation: Observation | Mapping[str, object],
        expected_exception: str | Mapping[str, object] | None = None,
    ) -> AtddVerificationResult:
        """Evaluate a return or expected exception and preserve traceability.

        If supplied, ``expected_exception`` inserts or replaces the ``exception``
        field before evaluation; it does not compare against an observed exception.
        ``None`` leaves the observation unchanged.
        Invalid or unsupported observations return an ``ERROR`` result.
        """
        try:
            normalized = _normalize_observation(observation, expected_exception)
        except (TypeError, ValueError) as error:
            return self._error(str(error))
        shape = _observation_shape(normalized)
        if shape not in self.supported_observation_shapes:
            return self._error(f'unsupported observation shape: {shape}')
        if shape == _OBSERVATION_ERROR:
            return self._error('observation-error: invalid observation')
        evaluation = evaluate_candidate(self.candidate, normalized)
        return AtddVerificationResult(
            requirement_id=self.requirement_id,
            svc_ids=self.svc_ids,
            generated_set_revision=self.generated_set_revision,
            verdict=evaluation.verdict,
            diagnostics=evaluation.diagnostics,
            evaluation=evaluation,
        )

    def _error(self, diagnostic: str) -> AtddVerificationResult:
        return AtddVerificationResult(
            requirement_id=self.requirement_id,
            svc_ids=self.svc_ids,
            generated_set_revision=self.generated_set_revision,
            verdict=Verdict.ERROR,
            diagnostics=(diagnostic,),
        )


@dataclass(frozen=True, slots=True)
class GeneratedVerificationSet:
    """Group the immutable property, candidate, and wrapper for a revision.

    Drafts can omit artifacts or SVC IDs. Readiness checks completeness and
    bindings independently of the shape validation performed here.
    """

    requirement_id: str
    requirement_revision: RequirementRevision
    revision: int
    property: candidates.Property | None
    candidate: candidates.OracleCandidate | None
    wrapper: AtddVerificationWrapper | None
    svc_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        traceability.artifact_id(self.requirement_id, traceability.REQUIREMENT_ID)
        if not isinstance(self.requirement_revision, RequirementRevision):
            fail(TypeError, 'requirement revision required')
        for artifact, record_type, diagnostic in (
            (self.property, candidates.Property, 'property record required'),
            (self.candidate, candidates.OracleCandidate, 'candidate record required'),
            (self.wrapper, AtddVerificationWrapper, 'wrapper record required'),
        ):
            if artifact is not None and not isinstance(artifact, record_type):
                fail(TypeError, diagnostic)
        validation.required_revision(self.revision)
        object.__setattr__(
            self,
            traceability.SVC_IDS,
            traceability.validated_svc_ids(self.svc_ids, allow_empty=True),
        )
