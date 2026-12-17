"""Serializable records used by clarification sessions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import cast

from invariant_clarification.domain.enums import ClarificationAnswer
from invariant_clarification.domain.errors import fail
from invariant_clarification.domain.evaluation import Evaluation
from invariant_clarification.domain.observation import Observation
from invariant_clarification.domain.types import JsonObject


def _text(candidate: object, name: str) -> str:
    if not isinstance(candidate, str):
        fail(TypeError, f'{name} string required')
    if not candidate:
        fail(ValueError, f'{name} required')
    return candidate


def _text_tuple(candidate: object, name: str) -> tuple[str, ...]:
    if not isinstance(candidate, list) or not all(
        isinstance(entry, str) for entry in candidate
    ):
        fail(TypeError, f'{name} string list required')
    return tuple(cast(tuple[str, ...], candidate))


def as_object(candidate: object) -> JsonObject:
    """Validate a serialized object."""
    if not isinstance(candidate, dict):
        fail(TypeError, 'object required')
    return candidate


@dataclass(frozen=True, slots=True)
class DistinguishingQuestion:
    """A question built from one observation with conflicting verdicts."""

    question_id: str
    observation: Observation
    evaluations: tuple[Evaluation, ...]
    score: int
    open: bool = True

    def to_dict(self) -> JsonObject:
        """Serialize the question."""
        return {
            'question_id': self.question_id,  # noqa: WPS226
            'observation': self.observation.to_dict(),  # noqa: WPS226
            'evaluations': [entry.to_dict() for entry in self.evaluations],  # noqa: WPS226
            'score': self.score,  # noqa: WPS226
            'open': self.open,
        }

    @classmethod
    def from_dict(cls, source: JsonObject) -> DistinguishingQuestion:
        """Restore a question from serialized data."""
        entries = source.get('evaluations')
        if not isinstance(entries, list):
            fail(TypeError, 'evaluations list required')
        open_value = source.get('open')
        if not isinstance(open_value, bool):
            fail(TypeError, 'open boolean required')
        score = source.get('score')
        if not isinstance(score, int) or isinstance(score, bool) or score < 1:
            fail(ValueError, 'positive score required')
        return cls(
            question_id=_text(source.get('question_id'), 'question_id'),
            observation=Observation.from_dict(as_object(source.get('observation'))),
            evaluations=tuple(
                Evaluation.from_dict(as_object(entry)) for entry in entries
            ),
            score=score,
            open=open_value,
        )


@dataclass(frozen=True, slots=True)
class EvaluatedObservation:
    """Store one evaluated observation from the finite selection set."""

    observation: Observation
    evaluations: tuple[Evaluation, ...]
    score: int

    def to_dict(self) -> JsonObject:
        """Serialize the evaluated observation."""
        return {
            'observation': self.observation.to_dict(),
            'evaluations': [entry.to_dict() for entry in self.evaluations],
            'score': self.score,
        }

    @classmethod
    def from_dict(cls, source: JsonObject) -> EvaluatedObservation:
        """Restore an evaluated observation."""
        entries = source.get('evaluations')
        score = source.get('score')
        if not isinstance(entries, list):
            fail(TypeError, 'evaluations list required')
        if not isinstance(score, int) or isinstance(score, bool) or score < 0:
            fail(ValueError, 'non-negative score required')
        return cls(
            observation=Observation.from_dict(as_object(source.get('observation'))),
            evaluations=tuple(
                Evaluation.from_dict(as_object(entry)) for entry in entries
            ),
            score=score,
        )


@dataclass(frozen=True, slots=True)
class ClarificationDecision:
    """A recorded answer to a clarification question."""

    question_id: str
    answer: ClarificationAnswer
    source: str
    basis: str
    excluded_candidate_ids: tuple[str, ...]

    def to_dict(self) -> JsonObject:
        """Serialize the decision."""
        return {
            'question_id': self.question_id,  # noqa: WPS226
            'answer': self.answer.value,
            'source': self.source,  # noqa: WPS226
            'basis': self.basis,  # noqa: WPS226
            'excluded_candidate_ids': list(self.excluded_candidate_ids),
        }

    @classmethod
    def from_dict(cls, source: JsonObject) -> ClarificationDecision:
        """Restore a decision from serialized data."""
        answer = source.get('answer')
        if not isinstance(answer, str):
            fail(TypeError, 'answer string required')
        return cls(
            question_id=_text(source.get('question_id'), 'question_id'),
            answer=ClarificationAnswer(answer),
            source=_text(source.get('source'), 'source'),
            basis=_text(source.get('basis'), 'basis'),
            excluded_candidate_ids=_text_tuple(
                source.get('excluded_candidate_ids'),
                'excluded_candidate_ids',
            ),
        )


@dataclass(frozen=True, slots=True)
class ApprovedRule:
    """A separately approved rule revision."""

    candidate_id: str
    rule: str
    property_revision: int
    scope: str
    source: str
    basis: str
    question_id: str
    observation: Observation

    def to_dict(self) -> JsonObject:
        """Serialize the approval."""
        return {
            'candidate_id': self.candidate_id,
            'rule': self.rule,
            'property_revision': self.property_revision,
            'scope': self.scope,
            'source': self.source,
            'basis': self.basis,
            'question_id': self.question_id,
            'observation': self.observation.to_dict(),
        }

    @classmethod
    def from_dict(cls, source: JsonObject) -> ApprovedRule:
        """Restore an approval from serialized data."""
        property_revision = source.get('property_revision')
        if not isinstance(property_revision, int) or isinstance(
            property_revision,
            bool,
        ):
            fail(TypeError, 'property revision integer required')
        return cls(
            candidate_id=_text(source.get('candidate_id'), 'candidate_id'),
            rule=_text(source.get('rule'), 'rule'),
            property_revision=property_revision,
            scope=_text(source.get('scope'), 'scope'),
            source=_text(source.get('source'), 'source'),
            basis=_text(source.get('basis'), 'basis'),
            question_id=_text(source.get('question_id'), 'question_id'),
            observation=Observation.from_dict(as_object(source.get('observation'))),
        )
