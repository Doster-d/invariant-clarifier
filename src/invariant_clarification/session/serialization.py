"""Snapshot serialization for clarification sessions."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from invariant_clarification.session.aggregate import ClarificationSession

from invariant_clarification.domain.candidates import OracleCandidate, Property
from invariant_clarification.domain.errors import fail
from invariant_clarification.domain.types import JsonObject, JsonValue
from invariant_clarification.domain.validation import required_string
from invariant_clarification.session.records import (
    ApprovedRule,
    ClarificationDecision,
    DistinguishingQuestion,
    EvaluatedObservation,
    as_object,
)


def _required_list(source: JsonObject, name: str) -> list[JsonValue]:
    entries = source.get(name)
    if not isinstance(entries, list):
        fail(TypeError, f'{name} list required')
    return entries


def _optional_list(source: JsonObject, name: str) -> list[JsonValue]:
    entries = source.get(name, [])
    if not isinstance(entries, list):
        fail(TypeError, f'{name} list required')
    return entries


def _revision_value(source: JsonObject) -> int:
    revision = source.get('revision')
    if not isinstance(revision, int) or isinstance(revision, bool) or revision < 0:
        fail(TypeError, 'non-negative revision integer required')
    return revision


def _current_question_id(source: JsonObject) -> str | None:
    question_id = source.get('current_question_id')
    if question_id is not None and not isinstance(question_id, str):
        fail(TypeError, 'current question ID required')
    return question_id


class SerializationMixin:
    """Serialize and restore a complete session snapshot."""

    def to_dict(self: ClarificationSession) -> JsonObject:
        """Serialize the complete session snapshot."""
        current_id = None
        if self.current_question is not None:
            current_id = self.current_question.question_id
        return {
            'project_id': self.project_id,
            'session_id': self.session_id,
            'property_spec': self.property_spec.to_dict(),
            'candidates': [candidate.to_dict() for candidate in self.candidates],
            'revision': self.revision,
            'questions': [question.to_dict() for question in self.questions],
            'evaluated_observations': [
                observation.to_dict() for observation in self.evaluated_observations
            ],
            'decisions': [decision.to_dict() for decision in self.decisions],
            'approvals': [approval.to_dict() for approval in self.approvals],
            'source_references': list(self.source_references),
            'current_question_id': current_id,
        }

    @classmethod
    def from_dict(  # noqa: WPS210
        cls: type[ClarificationSession],
        source: JsonObject,
    ) -> ClarificationSession:
        """Restore a complete session snapshot."""
        candidates = _required_list(source, 'candidates')
        questions = _required_list(source, 'questions')
        evaluated = _optional_list(source, 'evaluated_observations')
        decisions = _required_list(source, 'decisions')
        approvals = _required_list(source, 'approvals')
        references = _optional_list(source, 'source_references')
        session = cls(
            project_id=required_string(source.get('project_id'), 'project_id'),
            session_id=required_string(source.get('session_id'), 'session_id'),
            property_spec=Property.from_dict(as_object(source.get('property_spec'))),
            candidates=tuple(
                OracleCandidate.from_dict(as_object(entry))  # noqa: WPS204
                for entry in candidates
            ),
        )
        session._set_revision(_revision_value(source))
        session._set_questions(
            tuple(
                DistinguishingQuestion.from_dict(as_object(entry))
                for entry in questions
            )
        )
        session._set_evaluated_observations(
            tuple(
                EvaluatedObservation.from_dict(as_object(entry)) for entry in evaluated
            )
        )
        session._set_decisions(
            tuple(
                ClarificationDecision.from_dict(as_object(entry)) for entry in decisions
            )
        )
        session._set_approvals(
            tuple(ApprovedRule.from_dict(as_object(entry)) for entry in approvals)
        )
        session._set_source_references(
            tuple(required_string(entry, 'source_references') for entry in references)
        )
        session._restore_current_question(_current_question_id(source))
        return session

    def _restore_current_question(
        self: ClarificationSession,
        question_id: str | None,
    ) -> None:
        open_questions = tuple(question for question in self.questions if question.open)
        if len(open_questions) > 1:
            fail(ValueError, 'one open question required')
        if question_id is None:
            self._set_current_question(open_questions[0] if open_questions else None)
            return
        self._set_current_question(
            next(
                (
                    question
                    for question in self.questions
                    if question.question_id == question_id
                ),
                None,
            )
        )
        if self.current_question is None or not self.current_question.open:
            fail(ValueError, 'current question required')
