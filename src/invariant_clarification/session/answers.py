"""Clarification answer operations for sessions."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from invariant_clarification.session.aggregate import ClarificationSession

from dataclasses import replace

from reqstool_python_decorators.decorators.decorators import Requirements

from invariant_clarification.domain.enums import (
    CandidateStatus,
    ClarificationAnswer,
    Verdict,
)
from invariant_clarification.domain.errors import CandidateConflictError, fail
from invariant_clarification.models import OracleCandidate
from invariant_clarification.session.approval import ApprovalMixin
from invariant_clarification.session.records import (
    ClarificationDecision,
    DistinguishingQuestion,
)
from invariant_clarification.session.selection import active_candidates


def _text(candidate: object, name: str) -> str:
    if not isinstance(candidate, str) or not candidate:
        fail(ValueError, f'{name} required')
    return candidate


class AnswerMixin(ApprovalMixin):
    """Provide operations for applying clarification answers."""

    @Requirements('invariant-clarification:CORE_0003')
    def apply_answer(
        self: ClarificationSession,
        question_id: str,
        answer: ClarificationAnswer,
        *,
        source: str = 'user',
        basis: str = 'selected observation',
        proposed_candidate: OracleCandidate | None = None,
    ) -> ClarificationDecision:
        """Apply one answer and update candidate and question state.

        ``ACCEPT`` and ``REJECT`` close the question and exclude candidates
        with the contradictory verdict. ``DEFER`` leaves the question open.
        ``PROPOSE`` adds the supplied candidate without excluding candidates.

        Args:
            question_id: Identifier of the open question to answer.
            answer: Typed clarification response.
            source: Authority or source for the answer.
            basis: Reason for the answer.
            proposed_candidate: Candidate to add for a ``PROPOSE`` answer.

        Returns:
            The recorded clarification decision.

        Raises:
            CandidateConflictError: If the answer excludes every candidate.
            TypeError: If ``answer`` is not a ``ClarificationAnswer``.
            ValueError: If the question or answer data is invalid.
        """
        if not isinstance(answer, ClarificationAnswer):
            fail(TypeError, 'answer type required')
        question = self._question(question_id)
        if not question.open:
            fail(ValueError, 'question already resolved')
        source = _text(source, 'source')
        basis = _text(basis, 'basis')
        self._add_proposed_candidate(answer, proposed_candidate)
        excluded_ids = self._exclude_contradictory(question, answer)
        decision = ClarificationDecision(
            question_id=question_id,
            answer=answer,
            source=source,
            basis=basis,
            excluded_candidate_ids=excluded_ids,
        )
        self._set_decisions((*self.decisions, decision))
        if answer is not ClarificationAnswer.DEFER:
            self._close_question(question_id)
            self._set_current_question(None)
        self._advance_revision()
        self._record_source_reference(source)
        return decision

    def _add_proposed_candidate(
        self: ClarificationSession,
        answer: ClarificationAnswer,
        proposed_candidate: OracleCandidate | None,
    ) -> None:
        if answer is not ClarificationAnswer.PROPOSE:
            return
        if proposed_candidate is None:
            fail(ValueError, 'proposed candidate required')
        if proposed_candidate.candidate_id in {
            candidate.candidate_id for candidate in self.candidates
        }:
            fail(ValueError, 'unique candidate ID required')
        self._set_candidates((*self.candidates, proposed_candidate))

    def _exclude_contradictory(
        self: ClarificationSession,
        question: DistinguishingQuestion,
        answer: ClarificationAnswer,
    ) -> tuple[str, ...]:
        exclusion_verdict = {
            ClarificationAnswer.ACCEPT: Verdict.F,
            ClarificationAnswer.REJECT: Verdict.P,
        }.get(answer)
        if exclusion_verdict is None:
            return ()
        excluded_ids = tuple(
            evaluation.candidate_id
            for evaluation in question.evaluations
            if evaluation.verdict is exclusion_verdict
        )
        remaining = tuple(
            candidate
            for candidate in self.candidates
            if candidate.candidate_id not in excluded_ids
        )
        if not active_candidates(remaining):
            fail(CandidateConflictError, 'answer excludes every candidate')
        self._set_candidates(
            tuple(
                replace(
                    candidate,
                    status=CandidateStatus.EXCLUDED,
                )
                if candidate.candidate_id in excluded_ids
                else candidate
                for candidate in self.candidates
            )
        )
        return excluded_ids

    def _question(
        self: ClarificationSession,
        question_id: str,
    ) -> DistinguishingQuestion:
        for question in self.questions:
            if question.question_id == question_id:
                return question
        return fail(ValueError, f'unknown question {question_id}')

    def _close_question(
        self: ClarificationSession,
        question_id: str,
    ) -> None:
        self._set_questions(
            tuple(
                replace(question, open=False)
                if question.question_id == question_id
                else question
                for question in self.questions
            )
        )
