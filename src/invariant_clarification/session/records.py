"""Serializable records used by clarification sessions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import cast

from invariant_clarification.domain.enums import ClarificationAnswer
from invariant_clarification.domain.errors import fail
from invariant_clarification.domain.evaluation import Evaluation
from invariant_clarification.domain.observation import Observation
from invariant_clarification.domain.types import JsonObject

_EVALUATIONS_KEY = 'evaluations'
_EXCLUDED_IDS_KEY = 'excluded_candidate_ids'


def _text(candidate: object, name: str) -> str:
    if not isinstance(candidate, str):
        fail(TypeError, f'{name} string required')
    if not candidate:
        fail(ValueError, f'{name} required')
    return candidate


def _typed_tuple(
    candidate: object,
    name: str,
    item_type: type[object],
) -> tuple[object, ...]:
    if not isinstance(candidate, (list, tuple)) or not all(
        isinstance(entry, item_type) for entry in candidate
    ):
        fail(TypeError, f'{name} sequence required')
    return tuple(cast(tuple[object, ...], candidate))


def as_object(candidate: object) -> JsonObject:
    """Validate and return a serialized JSON object.

    Args:
        candidate: Value expected to be a dictionary.

    Returns:
        The same dictionary typed as a JSON object.

    Raises:
        TypeError: If ``candidate`` is not a dictionary.
    """
    if not isinstance(candidate, dict):
        fail(TypeError, 'object required')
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
            _EVALUATIONS_KEY,
            cast(
                tuple[Evaluation, ...],
                _typed_tuple(self.evaluations, _EVALUATIONS_KEY, Evaluation),
            ),
        )

    def to_dict(self) -> JsonObject:
        """Return the question as a JSON-compatible dictionary."""
        return {
            'question_id': self.question_id,  # noqa: WPS226
            'observation': self.observation.to_dict(),  # noqa: WPS226
            _EVALUATIONS_KEY: [entry.to_dict() for entry in self.evaluations],
            'score': self.score,  # noqa: WPS226
            'open': self.open,
        }

    @classmethod
    def from_dict(cls, source: JsonObject) -> DistinguishingQuestion:
        """Restore a question from a serialized JSON object.

        Args:
            source: Serialized question object.

        Returns:
            A validated distinguishing question.

        Raises:
            TypeError: If a serialized field has the wrong type.
            ValueError: If the score is not positive or an enum is invalid.
        """
        entries = source.get(_EVALUATIONS_KEY)
        if not isinstance(entries, list):
            fail(TypeError, f'{_EVALUATIONS_KEY} list required')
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
            _EVALUATIONS_KEY,
            cast(
                tuple[Evaluation, ...],
                _typed_tuple(self.evaluations, _EVALUATIONS_KEY, Evaluation),
            ),
        )

    def to_dict(self) -> JsonObject:
        """Return the evaluated observation as a JSON-compatible dictionary."""
        return {
            'observation': self.observation.to_dict(),
            _EVALUATIONS_KEY: [entry.to_dict() for entry in self.evaluations],
            'score': self.score,
        }

    @classmethod
    def from_dict(cls, source: JsonObject) -> EvaluatedObservation:
        """Restore an evaluated observation from a serialized JSON object.

        Args:
            source: Serialized evaluated-observation object.

        Returns:
            A validated evaluated observation.

        Raises:
            TypeError: If a serialized field has the wrong type.
            ValueError: If the score is negative.
        """
        entries = source.get(_EVALUATIONS_KEY)
        score = source.get('score')
        if not isinstance(entries, list):
            fail(TypeError, f'{_EVALUATIONS_KEY} list required')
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
    """Record an answer to a clarification question.

    Args:
        question_id: Identifier of the answered question.
        answer: Typed clarification response.
        source: Authority or source for the answer.
        basis: Reason for the answer.
        excluded_candidate_ids: Candidate IDs excluded by the answer.
    """

    question_id: str
    answer: ClarificationAnswer
    source: str
    basis: str
    excluded_candidate_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        """Normalize excluded candidate IDs to an immutable tuple."""
        object.__setattr__(
            self,
            _EXCLUDED_IDS_KEY,
            cast(
                tuple[str, ...],
                _typed_tuple(self.excluded_candidate_ids, _EXCLUDED_IDS_KEY, str),
            ),
        )

    def to_dict(self) -> JsonObject:
        """Return the clarification decision as a JSON-compatible dictionary."""
        return {
            'question_id': self.question_id,  # noqa: WPS226
            'answer': self.answer.value,
            'source': self.source,  # noqa: WPS226
            'basis': self.basis,  # noqa: WPS226
            _EXCLUDED_IDS_KEY: list(self.excluded_candidate_ids),
        }

    @classmethod
    def from_dict(cls, source: JsonObject) -> ClarificationDecision:
        """Restore a clarification decision from a serialized JSON object.

        Args:
            source: Serialized decision object.

        Returns:
            A validated clarification decision.

        Raises:
            TypeError: If a serialized field has the wrong type.
            ValueError: If the answer value is invalid.
        """
        answer = source.get('answer')
        if not isinstance(answer, str):
            fail(TypeError, 'answer string required')
        return cls(
            question_id=_text(source.get('question_id'), 'question_id'),
            answer=ClarificationAnswer(answer),
            source=_text(source.get('source'), 'source'),
            basis=_text(source.get('basis'), 'basis'),
            excluded_candidate_ids=cast(
                tuple[str, ...],
                _typed_tuple(
                    source.get(_EXCLUDED_IDS_KEY),
                    _EXCLUDED_IDS_KEY,
                    str,
                ),
            ),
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
            'observation': self.observation.to_dict(),
        }

    @classmethod
    def from_dict(cls, source: JsonObject) -> ApprovedRule:
        """Restore an approved rule from a serialized JSON object.

        Args:
            source: Serialized approved-rule object.

        Returns:
            A validated approved rule.

        Raises:
            TypeError: If the revision or serialized field types are invalid.
            ValueError: If a required text field is empty.
        """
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
