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
from invariant_clarification.session.record_payload import (
    EVALUATIONS_KEY,
    OBSERVATION_KEY,
    SCORE_KEY,
    as_object,
    decode_evaluation_payload,
    encode_evaluation_payload,
    evaluation_entries,
    typed_tuple,
)

_EXCLUDED_IDS_KEY = 'excluded_candidate_ids'
_PROPOSED_ID_KEY = 'proposed_candidate_id'
_CONTEXT_KEY = 'property_spec'
_CONFLICT_KEY = 'conflicting_question_id'


def _text(candidate: object, name: str) -> str:
    if not isinstance(candidate, str):
        fail(TypeError, f'{name} string required')
    if not candidate:
        fail(ValueError, f'{name} required')
    return candidate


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
        """Normalize evaluations to an immutable tuple."""
        object.__setattr__(
            self,
            EVALUATIONS_KEY,
            typed_tuple(self.evaluations, EVALUATIONS_KEY, Evaluation),
        )

    def to_dict(self) -> JsonObject:
        """Return the question as a JSON-compatible dictionary."""
        payload = encode_evaluation_payload(
            {'question_id': self.question_id},  # noqa: WPS226
            self.observation,
            self.evaluations,
            self.score,
        )
        payload['open'] = self.open
        return payload

    @classmethod
    def from_dict(cls, source: JsonObject) -> DistinguishingQuestion:
        """Decode a selected question with a positive split score."""
        entries = evaluation_entries(source)
        open_value = source.get('open')
        if not isinstance(open_value, bool):
            fail(TypeError, 'open boolean required')
        score = source.get(SCORE_KEY)
        if not isinstance(score, int) or isinstance(score, bool) or score < 1:
            fail(ValueError, 'positive score required')
        question_id = _text(source.get('question_id'), 'question_id')
        payload = decode_evaluation_payload(source, entries)
        return cls(
            question_id=question_id,
            observation=payload.observation,
            evaluations=payload.evaluations,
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
        """Normalize evaluations to an immutable tuple."""
        object.__setattr__(
            self,
            EVALUATIONS_KEY,
            typed_tuple(self.evaluations, EVALUATIONS_KEY, Evaluation),
        )

    def to_dict(self) -> JsonObject:
        """Return the evaluated observation as a JSON-compatible dictionary."""
        return encode_evaluation_payload(
            {}, self.observation, self.evaluations, self.score
        )

    @classmethod
    def from_dict(cls, source: JsonObject) -> EvaluatedObservation:
        """Decode an evaluation; a zero score means no P/F split."""
        entries = evaluation_entries(source)
        score = source.get(SCORE_KEY)
        if not isinstance(score, int) or isinstance(score, bool) or score < 0:
            fail(ValueError, 'non-negative score required')
        observation, evaluations = decode_evaluation_payload(source, entries)
        return cls(
            observation=observation,
            evaluations=evaluations,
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
            typed_tuple(self.excluded_candidate_ids, _EXCLUDED_IDS_KEY, str),
        )

    def to_dict(self) -> JsonObject:
        """Return the clarification decision as a JSON-compatible dictionary."""
        payload: dict[str, JsonValue] = {
            'question_id': self.question_id,  # noqa: WPS226
            'answer': self.answer.value,
            'source': self.source,  # noqa: WPS226
            'basis': self.basis,  # noqa: WPS226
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
        question_id = _text(source.get('question_id'), 'question_id')
        answer = ClarificationAnswer(answer_value)
        proposed_id = source.get(_PROPOSED_ID_KEY)
        if proposed_id is not None:
            if answer is not ClarificationAnswer.PROPOSE:
                fail(ValueError, 'proposed candidate ID requires a proposal')
            proposed_id = _text(proposed_id, _PROPOSED_ID_KEY)
        return cls(
            question_id=question_id,
            answer=answer,
            source=_text(source.get('source'), 'source'),
            basis=_text(source.get('basis'), 'basis'),
            excluded_candidate_ids=typed_tuple(
                source.get(_EXCLUDED_IDS_KEY),
                _EXCLUDED_IDS_KEY,
                str,
            ),
            proposed_candidate_id=proposed_id,
            property_spec=Property.from_dict(as_object(source[_CONTEXT_KEY]))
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
            'source': self.source,
            'basis': self.basis,
            'question_id': self.question_id,
            OBSERVATION_KEY: self.observation.to_dict(),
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
            source=_text(source.get('source'), 'source'),
            basis=_text(source.get('basis'), 'basis'),
            question_id=_text(source.get('question_id'), 'question_id'),
            observation=Observation.from_dict(as_object(source.get(OBSERVATION_KEY))),
        )
