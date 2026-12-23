"""Encode session snapshots and decode validated persisted state."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from invariant_clarification.domain import (
    JsonObject,
    OracleCandidate,
    Property,
    frozen,
    types,
)
from invariant_clarification.domain.errors import fail
from invariant_clarification.domain.validation import required_string
from invariant_clarification.session._selection_history import (
    resolved_questions,
    validate_questions,
)
from invariant_clarification.session.record_payload import as_object
from invariant_clarification.session.records import (
    ApprovedRule,
    ClarificationDecision,
    DistinguishingQuestion,
    EvaluatedObservation,
)
from invariant_clarification.session.selection_ops import find_question

if TYPE_CHECKING:
    from invariant_clarification.session.aggregate import ClarificationSession


@dataclass(frozen=True, slots=True)
class SnapshotHistory:
    """Validated history loaded from a session snapshot."""

    revision: int
    questions: tuple[DistinguishingQuestion, ...]
    evaluated_observations: tuple[EvaluatedObservation, ...]
    decisions: tuple[ClarificationDecision, ...]
    approvals: tuple[ApprovedRule, ...]
    source_references: tuple[str, ...]
    current_question: DistinguishingQuestion | None


def encode_snapshot(session: ClarificationSession) -> JsonObject:
    """Serialize the complete session snapshot without changing the session."""
    current_question = session.current_question
    return {
        'project_id': session.project_id,
        'session_id': session.session_id,
        'property_spec': session.property_spec.to_dict(),
        'candidates': [
            candidate.to_dict() for candidate in session.recorded_candidates
        ],
        'revision': session.revision,
        'questions': [question.to_dict() for question in session.questions],
        'evaluated_observations': [
            observation.to_dict() for observation in session.evaluated_observations
        ],
        'decisions': [decision.to_dict() for decision in session.decisions],
        'approvals': [approval.to_dict() for approval in session.approvals],
        'source_references': list(session.source_references),
        'current_question_id': current_question.question_id
        if current_question
        else None,
    }


def decode_snapshot_list[Entry](
    source: JsonObject,
    name: str,
    decode: Callable[[object], Entry],
    *,
    optional: bool = False,
) -> tuple[Entry, ...]:
    """Restore an ordered record collection, preserving optional legacy fields."""
    entries = source.get(name, () if optional else None)
    if not types.is_json_array(entries):
        fail(TypeError, f'{name} list required')
    return tuple(decode(entry) for entry in entries)


def decode_rules(source: JsonObject) -> tuple[Property, tuple[OracleCandidate, ...]]:
    """Restore the property and its candidate definitions."""
    property_spec = Property.from_dict(as_object(source.get('property_spec')))
    candidates = decode_snapshot_list(
        source,
        'candidates',
        lambda entry: OracleCandidate.from_dict(as_object(entry)),
    )
    return property_spec, candidates


def decode_history(
    source: JsonObject,
    candidates: tuple[OracleCandidate, ...],
) -> SnapshotHistory:
    """Restore history, checking the trace from approvals to resolved questions."""
    revision = source.get('revision')
    if not isinstance(revision, int) or isinstance(revision, bool) or revision < 0:
        fail(TypeError, 'non-negative revision integer required')
    questions = decode_snapshot_list(
        source,
        'questions',
        lambda entry: DistinguishingQuestion.from_dict(as_object(entry)),
    )
    current_question = _restore_current_question(source, questions)
    validate_questions(
        required_string(source.get('session_id'), 'session_id'), questions, candidates
    )
    decisions, approvals = _decode_resolution_history(source, candidates, questions)
    return SnapshotHistory(
        revision=revision,
        questions=questions,
        evaluated_observations=decode_snapshot_list(
            source,
            'evaluated_observations',
            lambda entry: EvaluatedObservation.from_dict(as_object(entry)),
            optional=True,
        ),
        decisions=decisions,
        approvals=approvals,
        source_references=decode_snapshot_list(
            source,
            'source_references',
            lambda entry: required_string(entry, 'source_references'),
            optional=True,
        ),
        current_question=current_question,
    )


def _decode_resolution_history(
    source: JsonObject,
    candidates: tuple[OracleCandidate, ...],
    questions: tuple[DistinguishingQuestion, ...],
) -> tuple[tuple[ClarificationDecision, ...], tuple[ApprovedRule, ...]]:
    decisions = decode_snapshot_list(
        source,
        'decisions',
        lambda entry: ClarificationDecision.from_dict(as_object(entry)),
    )
    proposed_ids = {
        decision.proposed_candidate_id
        for decision in decisions
        if decision.proposed_candidate_id is not None
    }
    if proposed_ids and not proposed_ids.issubset(
        candidate.candidate_id for candidate in candidates
    ):
        fail(ValueError, 'proposed candidate ID not found in session candidates')
    resolved_ids = resolved_questions(questions, decisions)
    closed_questions = {
        question.question_id: question.observation.value
        for question in questions
        if not question.open
    }
    if resolved_ids != closed_questions.keys():
        fail(ValueError, 'question state does not match decision resolution')
    approvals = decode_snapshot_list(
        source,
        'approvals',
        lambda entry: ApprovedRule.from_dict(as_object(entry)),
    )
    if any(
        not frozen.same_json(
            closed_questions.get(approval.question_id),
            approval.observation.value,
        )
        for approval in approvals
    ):
        fail(ValueError, 'approval does not match a resolved question')
    return decisions, approvals


def _restore_current_question(
    source: JsonObject,
    questions: tuple[DistinguishingQuestion, ...],
) -> DistinguishingQuestion | None:
    question_id = source.get('current_question_id')
    if question_id is not None and not isinstance(question_id, str):
        fail(TypeError, 'current question ID required')
    open_questions = tuple(question for question in questions if question.open)
    if len(open_questions) > 1:
        fail(ValueError, 'one open question required')
    if question_id is None:
        return open_questions[0] if open_questions else None
    question = find_question(questions, question_id)
    if question is None or not question.open:
        fail(ValueError, 'current question required')
    return question
