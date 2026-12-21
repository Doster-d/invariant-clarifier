"""Reuse definite answers only within the session's open property revision."""

from __future__ import annotations

from types import MappingProxyType
from typing import TYPE_CHECKING

from invariant_clarification.domain.candidates import OracleCandidate
from invariant_clarification.domain.enums import (
    CandidateStatus,
    ClarificationAnswer,
    Verdict,
)
from invariant_clarification.domain.errors import fail
from invariant_clarification.oracle.evaluator import evaluate_candidate
from invariant_clarification.session.records import ClarificationDecision

if TYPE_CHECKING:
    from invariant_clarification.session.aggregate import ClarificationSession

EXCLUDED_VERDICTS = MappingProxyType(
    {
        ClarificationAnswer.ACCEPT: Verdict.F,
        ClarificationAnswer.REJECT: Verdict.P,
    }
)


def first_conflict(
    session: ClarificationSession, proposed: OracleCandidate
) -> str | None:
    """Return the earliest definite answer contradicted by a later interpretation."""
    prior = {
        decision.question_id: EXCLUDED_VERDICTS[decision.answer]
        for decision in session.decisions
        if decision.answer in EXCLUDED_VERDICTS
    }
    for question in session.questions:
        contrary = prior.get(question.question_id)
        if contrary is None:
            continue
        if evaluate_candidate(proposed, question.observation).verdict is contrary:
            return question.question_id
    return None


def restored_candidates(session: ClarificationSession) -> tuple[OracleCandidate, ...]:
    """Older versions admitted proposals without checking prior definite answers."""
    candidates = session.candidates
    if session.approvals or not any(
        decision.answer is ClarificationAnswer.PROPOSE
        and decision.property_spec is None
        for decision in session.decisions
    ):
        return candidates
    # The earliest snapshots did not store the proposed ID. Only a proposal can
    # introduce a candidate missing from the first question's active set.
    initial = {entry.candidate_id for entry in session.questions[0].evaluations}
    return tuple(
        candidate.with_status(CandidateStatus.EXCLUDED)
        if candidate.status is CandidateStatus.ACTIVE
        and candidate.candidate_id not in initial
        and first_conflict(session, candidate) is not None
        else candidate
        for candidate in candidates
    )


def validate_conflicts(decisions: tuple[ClarificationDecision, ...]) -> None:
    """Keep each proposal exclusion tied to a previous definite answer."""
    definite: set[str] = set()
    for decision in decisions:
        conflict = decision.conflicting_question_id
        if decision.answer in EXCLUDED_VERDICTS:
            definite.add(decision.question_id)
        if conflict is not None and (
            decision.answer is not ClarificationAnswer.PROPOSE
            or conflict not in definite
            or not _single_exclusion(decision)
        ):
            fail(ValueError, 'proposal conflict requires an earlier definite answer')


def _single_exclusion(decision: ClarificationDecision) -> bool:
    """An old record may omit the proposal ID; never infer or overwrite it."""
    if len(decision.excluded_candidate_ids) != 1:
        return False
    return decision.proposed_candidate_id in (None, decision.excluded_candidate_ids[0])
