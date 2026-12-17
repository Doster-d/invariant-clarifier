"""Selection operations for clarification sessions."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from invariant_clarification.session.aggregate import ClarificationSession

from dataclasses import replace

from reqstool_python_decorators.decorators.decorators import Requirements

from invariant_clarification.domain.enums import PropertyStatus
from invariant_clarification.domain.errors import fail
from invariant_clarification.models import Observation, OracleCandidate
from invariant_clarification.session.answers import AnswerMixin
from invariant_clarification.session.records import DistinguishingQuestion
from invariant_clarification.session.selection import (
    active_candidates,
    evaluate_observations,
    select_from_evaluated,
)


def _next_question_id(session_id: str, question_count: int) -> str:
    return ':'.join((session_id, 'q', str(question_count + 1)))


class SelectionMixin(AnswerMixin):
    """Provide deterministic question selection."""

    @property
    def active_candidates(
        self: ClarificationSession,
    ) -> tuple[OracleCandidate, ...]:
        """Return candidates that can still participate in clarification."""
        return active_candidates(self.candidates)

    @Requirements('invariant-clarification:CORE_0002')
    def select_question(
        self: ClarificationSession,
        observations: tuple[Observation, ...],
    ) -> DistinguishingQuestion | None:
        """Evaluate observations and store the selected question."""
        if self.property_spec.status is PropertyStatus.APPROVED:
            fail(ValueError, 'approved property cannot be clarified')
        if self.current_question is not None and self.current_question.open:
            return self.current_question
        self._set_evaluated_observations(
            evaluate_observations(
                self.active_candidates,
                observations,
            )
        )
        question = select_from_evaluated(self.evaluated_observations)
        if question is None:
            self._advance_revision()
            return None
        question = self._assign_question_id(question)
        self._set_questions((*self.questions, question))
        self._set_current_question(question)
        self._advance_revision()
        return question

    def _assign_question_id(
        self: ClarificationSession,
        question: DistinguishingQuestion,
    ) -> DistinguishingQuestion:
        """Assign the next stable question identifier."""
        identifier = _next_question_id(self.session_id, len(self.questions))
        return replace(question, question_id=identifier)
