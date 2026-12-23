"""Serializable records used by clarification sessions."""

from __future__ import annotations

from dataclasses import dataclass

from invariant_clarification.domain.candidates import Property
from invariant_clarification.domain.enums import ClarificationAnswer
from invariant_clarification.domain.errors import fail
from invariant_clarification.domain.evaluation import Evaluation
from invariant_clarification.domain.observation import Observation
from invariant_clarification.domain.types import JsonObject, JsonValue
from invariant_clarification.domain.validation import required_revision
from invariant_clarification.session import record_payload

_EXCLUDED_IDS_KEY = 'excluded_candidate_ids'
_PROPOSED_ID_KEY = 'proposed_candidate_id'
_CONTEXT_KEY = 'property_spec'
_CONFLICT_KEY = 'conflicting_question_id'
_QUESTION_ID_KEY = 'question_id'
_SOURCE_KEY = 'source'
_BASIS_KEY = 'basis'


def _text(candidate: object, name: str) -> str:
    if not isinstance(candidate, str):
        fail(TypeError, f'{name} string required')
    if not candidate:
        fail(ValueError, f'{name} required')
    return candidate


def _validated_evaluations(
    candidate: object,
    saved_score: int,
    *,
    distinguishing: bool,
) -> tuple[Evaluation, ...]:
    entries = record_payload.typed_tuple(
        candidate, record_payload.EVALUATIONS_KEY, Evaluation
    )
    declared_score = record_payload.require_score(
        saved_score, distinguishing=distinguishing
    )
    if declared_score != record_payload.score(entries):
        fail(ValueError, 'score does not match P/F verdicts')
    return entries


@dataclass(frozen=True, slots=True)
class DistinguishingQuestion:
    """Store one selected observation and its candidate evaluations.

    Args:
        question_id: Stable identifier assigned to the question.
        observation: Observation shown to the user.
        evaluations: Candidate evaluations for the observation.
        score: Positive/negative split score used for selection.
        open: Whether the question still awaits an answer.
    """

    question_id: str
    observation: Observation
    evaluations: tuple[Evaluation, ...]
    score: int
    open: bool = True

    def __post_init__(self) -> None:
        """Normalize the evaluations and require the actual positive split score."""
        object.__setattr__(
            self,
            record_payload.EVALUATIONS_KEY,
            _validated_evaluations(self.evaluations, self.score, distinguishing=True),
        )

    def to_dict(self) -> JsonObject:
        """Return the question as a JSON-compatible dictionary."""
        payload = record_payload.encode_evaluation_payload(
            {_QUESTION_ID_KEY: self.question_id},
            self.observation,
            self.evaluations,
            self.score,
        )
        payload['open'] = self.open
        return payload

    @classmethod
    def from_dict(cls, source: JsonObject) -> DistinguishingQuestion:
        """Decode a selected question with a positive split score."""
        entries = record_payload.evaluation_entries(source)
        open_value = source.get('open')
        if not isinstance(open_value, bool):
            fail(TypeError, 'open boolean required')
        score = record_payload.require_score(
            source.get(record_payload.SCORE_KEY), distinguishing=True
        )
        return cls(
            _text(source.get(_QUESTION_ID_KEY), _QUESTION_ID_KEY),
            *record_payload.decode_evaluation_payload(source, entries),
            score=score,
            open=open_value,
        )


@dataclass(frozen=True, slots=True)
class EvaluatedObservation:
    """Store one finite-set observation and its candidate evaluations.

    Args:
        observation: Observation evaluated against the active candidates.
        evaluations: Candidate evaluations for the observation.
        score: Positive/negative split score for the evaluations.
    """

    observation: Observation
    evaluations: tuple[Evaluation, ...]
    score: int

    def __post_init__(self) -> None:
        """Normalize the evaluations and require the actual split score."""
        object.__setattr__(
            self,
            record_payload.EVALUATIONS_KEY,
            _validated_evaluations(self.evaluations, self.score, distinguishing=False),
        )

    def to_dict(self) -> JsonObject:
        """Return the evaluated observation as a JSON-compatible dictionary."""
        return record_payload.encode_evaluation_payload(
            {}, self.observation, self.evaluations, self.score
        )

    @classmethod
    def from_dict(cls, source: JsonObject) -> EvaluatedObservation:
        """Decode an evaluation; a zero score means no P/F split."""
        entries = record_payload.evaluation_entries(source)
        score = record_payload.require_score(
            source.get(record_payload.SCORE_KEY), distinguishing=False
        )
        return cls(
            *record_payload.decode_evaluation_payload(source, entries),
            score=score,
        )


@dataclass(frozen=True, slots=True)
class ClarificationDecision:
    """Record an answer to a clarification question.

    Args:
        question_id: Identifier of the answered question.
        answer: Typed clarification response.
        source: Authority or source for the answer.
        basis: Reason for the answer.
        excluded_candidate_ids: Candidate IDs excluded by the answer.
        proposed_candidate_id: Candidate added by a proposal, if recorded.
        property_spec: Property as presented, absent only on older records.
        conflicting_question_id: Earlier definite answer that ruled out the proposal.
    """

    question_id: str
    answer: ClarificationAnswer
    source: str
    basis: str
    excluded_candidate_ids: tuple[str, ...]
    proposed_candidate_id: str | None = None
    property_spec: Property | None = None
    conflicting_question_id: str | None = None

    def __post_init__(self) -> None:
        """Normalize excluded candidate IDs to an immutable tuple."""
        object.__setattr__(
            self,
            _EXCLUDED_IDS_KEY,
            record_payload.typed_tuple(
                self.excluded_candidate_ids, _EXCLUDED_IDS_KEY, str
            ),
        )

    def to_dict(self) -> JsonObject:
        """Return the clarification decision as a JSON-compatible dictionary."""
        payload: dict[str, JsonValue] = {
            _QUESTION_ID_KEY: self.question_id,
            'answer': self.answer.value,
            _SOURCE_KEY: self.source,
            _BASIS_KEY: self.basis,
            _EXCLUDED_IDS_KEY: list(self.excluded_candidate_ids),
        }
        if self.proposed_candidate_id is not None:
            payload[_PROPOSED_ID_KEY] = self.proposed_candidate_id
        if self.property_spec is not None:
            payload[_CONTEXT_KEY] = self.property_spec.to_dict()
        if self.conflicting_question_id is not None:
            payload[_CONFLICT_KEY] = self.conflicting_question_id
        return payload

    @classmethod
    def from_dict(cls, source: JsonObject) -> ClarificationDecision:
        """Decode the answer enum and optional proposal provenance."""
        answer_value = source.get('answer')
        if not isinstance(answer_value, str):
            fail(TypeError, 'answer string required')
        question_id = _text(source.get(_QUESTION_ID_KEY), _QUESTION_ID_KEY)
        answer = ClarificationAnswer(answer_value)
        proposed_id = source.get(_PROPOSED_ID_KEY)
        if proposed_id is not None:
            if answer is not ClarificationAnswer.PROPOSE:
                fail(ValueError, 'proposed candidate ID requires a proposal')
            proposed_id = _text(proposed_id, _PROPOSED_ID_KEY)
        return cls(
            question_id=question_id,
            answer=answer,
            source=_text(source.get(_SOURCE_KEY), _SOURCE_KEY),
            basis=_text(source.get(_BASIS_KEY), _BASIS_KEY),
            excluded_candidate_ids=record_payload.typed_tuple(
                source.get(_EXCLUDED_IDS_KEY),
                _EXCLUDED_IDS_KEY,
                str,
            ),
            proposed_candidate_id=proposed_id,
            property_spec=Property.from_dict(
                record_payload.as_object(source[_CONTEXT_KEY])
            )
            if _CONTEXT_KEY in source
            else None,
            conflicting_question_id=_text(source[_CONFLICT_KEY], _CONFLICT_KEY)
            if _CONFLICT_KEY in source
            else None,
        )


@dataclass(frozen=True, slots=True)
class ApprovedRule:
    """Record an approved property rule revision.

    Args:
        candidate_id: Identifier of the approved candidate.
        rule: Rule text taken from the candidate interpretation.
        property_revision: Revision created by the approval.
        scope: Scope recorded for the revision.
        source: Authority or source for the approval.
        basis: Reason for the approval.
        question_id: Resolved question supporting the approval.
        observation: Observation used to resolve the question.
    """

    candidate_id: str
    rule: str
    property_revision: int
    scope: str
    source: str
    basis: str
    question_id: str
    observation: Observation

    def to_dict(self) -> JsonObject:
        """Return the approved rule as a JSON-compatible dictionary."""
        return {
            'candidate_id': self.candidate_id,
            'rule': self.rule,
            'property_revision': self.property_revision,
            'scope': self.scope,
            _SOURCE_KEY: self.source,
            _BASIS_KEY: self.basis,
            _QUESTION_ID_KEY: self.question_id,
            record_payload.OBSERVATION_KEY: self.observation.to_dict(),
        }

    @classmethod
    def from_dict(cls, source: JsonObject) -> ApprovedRule:
        """Decode an approved rule with a positive property revision."""
        property_revision = source.get('property_revision')
        if not isinstance(property_revision, int) or isinstance(
            property_revision,
            bool,
        ):
            fail(TypeError, 'property revision integer required')
        return cls(
            candidate_id=_text(source.get('candidate_id'), 'candidate_id'),
            rule=_text(source.get('rule'), 'rule'),
            property_revision=required_revision(property_revision),
            scope=_text(source.get('scope'), 'scope'),
            source=_text(source.get(_SOURCE_KEY), _SOURCE_KEY),
            basis=_text(source.get(_BASIS_KEY), _BASIS_KEY),
            question_id=_text(source.get(_QUESTION_ID_KEY), _QUESTION_ID_KEY),
            observation=Observation.from_dict(
                record_payload.as_object(source.get(record_payload.OBSERVATION_KEY))
            ),
        )
