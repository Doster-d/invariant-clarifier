"""Stable identity and lookup for recorded clarification questions."""

from dataclasses import replace

from invariant_clarification.domain.candidates import OracleCandidate
from invariant_clarification.domain.enums import ClarificationAnswer
from invariant_clarification.domain.errors import fail
from invariant_clarification.session.records import (
    ClarificationDecision,
    DistinguishingQuestion,
)


def find_question(
    questions: tuple[DistinguishingQuestion, ...],
    question_id: str,
) -> DistinguishingQuestion | None:
    """Find a recorded question by its stable identifier."""
    return next(
        (question for question in questions if question.question_id == question_id),
        None,
    )


def close_question(
    questions: tuple[DistinguishingQuestion, ...],
    question_id: str,
) -> tuple[DistinguishingQuestion, ...]:
    """Close the matching question without changing the order of the history."""
    return tuple(
        replace(question, open=False)
        if question.question_id == question_id
        else question
        for question in questions
    )


def question_identifier(session_id: str, position: int) -> str:
    """Namespace the one-based question number by session."""
    return f'{session_id}:q:{position}'


def identify_question(
    question: DistinguishingQuestion,
    session_id: str,
    question_count: int,
) -> DistinguishingQuestion:
    """Assign the next stable identifier in the session."""
    identifier = question_identifier(session_id, question_count + 1)
    return replace(question, question_id=identifier)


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
        if decision.answer is not ClarificationAnswer.DEFER:
            resolved.add(decision.question_id)
            current = next(pending, None)
    return resolved


def validate_questions(
    session_id: str,
    questions: tuple[DistinguishingQuestion, ...],
    candidates: tuple[OracleCandidate, ...],
) -> None:
    """Reject evaluations that refer to a foreign session or unknown candidates."""
    known = {candidate.candidate_id for candidate in candidates}
    for position, question in enumerate(questions, start=1):
        if question.question_id != question_identifier(session_id, position):
            fail(ValueError, 'question ID does not match the session')
        evaluated = {entry.candidate_id for entry in question.evaluations}
        if len(evaluated) != len(question.evaluations) or not evaluated <= known:
            fail(ValueError, 'invalid question evaluations')
