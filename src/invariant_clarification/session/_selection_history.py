"""Validate recorded selections and their resolution without rerunning CEL."""

from __future__ import annotations

from typing import TYPE_CHECKING

from invariant_clarification.domain.candidates import OracleCandidate
from invariant_clarification.domain.enums import ClarificationAnswer
from invariant_clarification.domain.errors import fail
from invariant_clarification.domain.evaluation import Evaluation
from invariant_clarification.domain.frozen import same_json
from invariant_clarification.session.records import (
    ClarificationDecision,
    DistinguishingQuestion,
)
from invariant_clarification.session.replay import exclusions_for
from invariant_clarification.session.selection import select_from_evaluated
from invariant_clarification.session.selection_ops import question_identifier

if TYPE_CHECKING:
    from invariant_clarification.session.serialization import SnapshotHistory


def resolved_questions(
    questions: tuple[DistinguishingQuestion, ...],
    decisions: tuple[ClarificationDecision, ...],
) -> set[str]:
    """Each recorded answer targets the first question not already resolved."""
    pending = iter(questions)
    current = next(pending, None)
    resolved: set[str] = set()
    for decision in decisions:
        if current is None or decision.question_id != current.question_id:
            fail(ValueError, 'decision order does not match question history')
        _validate_answer_exclusions(current, decision)
        if decision.answer is not ClarificationAnswer.DEFER:
            resolved.add(decision.question_id)
            current = next(pending, None)
    return resolved


def _validate_answer_exclusions(
    question: DistinguishingQuestion, decision: ClarificationDecision
) -> None:
    if decision.answer is ClarificationAnswer.PROPOSE:
        if decision.conflicting_question_id is None and decision.excluded_candidate_ids:
            fail(ValueError, 'proposal exclusions require an earlier conflict')
        return
    if decision.excluded_candidate_ids != exclusions_for(question, decision.answer):
        fail(ValueError, 'decision exclusions do not match question verdicts')


def validate_questions(
    session_id: str,
    questions: tuple[DistinguishingQuestion, ...],
    candidates: tuple[OracleCandidate, ...],
) -> None:
    """Require stable IDs and candidate evaluations in their original order."""
    positions = {
        candidate.candidate_id: index for index, candidate in enumerate(candidates)
    }
    for position, question in enumerate(questions, start=1):
        if question.question_id != question_identifier(session_id, position):
            fail(ValueError, 'question ID does not match the session')
        _validate_evaluation_order(question.evaluations, positions)


def _validate_evaluation_order(
    evaluations: tuple[Evaluation, ...], positions: dict[str, int]
) -> None:
    previous = -1
    for entry in evaluations:
        position = positions.get(entry.candidate_id, -1)
        if position <= previous:
            fail(ValueError, 'invalid question evaluations')
        previous = position


def _candidate_ids(evaluations: tuple[Evaluation, ...]) -> tuple[str, ...]:
    return tuple(entry.candidate_id for entry in evaluations)


def validate_selection_batch(
    history: SnapshotHistory,
    candidates: tuple[OracleCandidate, ...],
    active: set[str],
    possibly_excluded: set[str],
) -> None:
    """Check the latest selection without executing saved CEL expressions."""
    evaluated = history.evaluated_observations
    if not evaluated:
        # Older snapshots lack the batch; serializing them preserves an empty list.
        return
    winner = select_from_evaluated(evaluated)
    if winner is None:
        if history.current_question is not None or not active:
            fail(ValueError, 'evaluation batch is missing its distinguishing split')
        reported = {entry.candidate_id for entry in evaluated[0].evaluations}
        if not active <= reported or not (reported - active) <= possibly_excluded:
            fail(ValueError, 'evaluation batch does not match the candidate set')
        expected = tuple(
            entry.candidate_id for entry in candidates if entry.candidate_id in reported
        )
    else:
        expected = _check_selected_question(history.questions, winner)
    if any(_candidate_ids(entry.evaluations) != expected for entry in evaluated):
        fail(ValueError, 'evaluation batch does not match the candidate set')


def _check_selected_question(
    questions: tuple[DistinguishingQuestion, ...], winner: DistinguishingQuestion
) -> tuple[str, ...]:
    if not questions:
        fail(ValueError, 'evaluation batch has an unrecorded selected question')
    latest = questions[-1]
    if (
        latest.score != winner.score
        or latest.evaluations != winner.evaluations
        or not same_json(latest.observation.value, winner.observation.value)
    ):
        fail(ValueError, 'selected question does not match the evaluation batch')
    return _candidate_ids(winner.evaluations)
