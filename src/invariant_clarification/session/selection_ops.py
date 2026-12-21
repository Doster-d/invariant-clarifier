"""Stable identity and lookup for recorded clarification questions."""

from dataclasses import replace

from invariant_clarification.session.records import DistinguishingQuestion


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


def identify_question(
    question: DistinguishingQuestion,
    session_id: str,
    question_count: int,
) -> DistinguishingQuestion:
    """Assign the next stable identifier in the session."""
    identifier = ':'.join((session_id, 'q', str(question_count + 1)))
    return replace(question, question_id=identifier)
