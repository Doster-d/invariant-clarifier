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
from invariant_clarification.session.records import (
    ClarificationDecision,
    DistinguishingQuestion,
)

if TYPE_CHECKING:
    from invariant_clarification.session.aggregate import ClarificationSession

EXCLUDED_VERDICTS = MappingProxyType(
    {
        ClarificationAnswer.ACCEPT: Verdict.F,
        ClarificationAnswer.REJECT: Verdict.P,
    }
)


def exclusions_for(
    question: DistinguishingQuestion, answer: ClarificationAnswer
) -> tuple[str, ...]:
    """Return recorded candidates opposed to a definite answer."""
    verdict = EXCLUDED_VERDICTS.get(answer)
    if verdict is None:
        return ()
    return tuple(
        entry.candidate_id for entry in question.evaluations if entry.verdict is verdict
    )


def proposal_additions(
    decisions: tuple[ClarificationDecision, ...],
    candidates: tuple[OracleCandidate, ...],
) -> dict[str, OracleCandidate]:
    """Match appended candidate positions without filling absent proposal IDs."""
    proposals = [
        entry for entry in decisions if entry.answer is ClarificationAnswer.PROPOSE
    ]
    initial_count = len(candidates) - len(proposals)
    if initial_count < 1:
        fail(ValueError, 'proposal history does not match the candidate list')
    return {
        decision.question_id: candidates[position]
        for position, decision in enumerate(proposals, start=initial_count)
    }


def first_conflict(
    session: ClarificationSession, proposed: OracleCandidate
) -> str | None:
    """Return the earliest definite answer contradicted by a later interpretation."""
    return _first_conflict(session, proposed)


def _first_conflict(
    session: ClarificationSession,
    proposed: OracleCandidate,
    *,
    until: str | None = None,
) -> str | None:
    prior = {
        decision.question_id: EXCLUDED_VERDICTS[decision.answer]
        for decision in session.decisions
        if decision.answer in EXCLUDED_VERDICTS
    }
    for question in session.questions:
        if question.question_id == until:
            break
        contrary = prior.get(question.question_id)
        if contrary is None:
            continue
        if evaluate_candidate(proposed, question.observation).verdict is contrary:
            return question.question_id
    return None


def restored_candidates(session: ClarificationSession) -> tuple[OracleCandidate, ...]:
    """Older versions admitted proposals without checking prior definite answers."""
    candidates = session.candidates
    if session.approvals:
        return candidates
    legacy = [
        decision
        for decision in session.decisions
        if decision.answer is ClarificationAnswer.PROPOSE
        and decision.property_spec is None
    ]
    if not legacy:
        return candidates
    # Only proposals from older versions need this compatibility check. Their
    # candidates did not participate in the questions answered before introduction.
    by_question = proposal_additions(session.decisions, candidates)
    incompatible = {
        proposed.candidate_id
        for decision in legacy
        if (
            (proposed := by_question[decision.question_id]).status
            is CandidateStatus.ACTIVE
            and _first_conflict(session, proposed, until=decision.question_id)
            is not None
        )
    }
    if not incompatible:
        return candidates
    return tuple(
        candidate.with_status(CandidateStatus.EXCLUDED)
        if candidate.candidate_id in incompatible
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
