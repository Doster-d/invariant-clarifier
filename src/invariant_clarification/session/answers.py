"""Candidate changes implied by a clarification answer."""

from types import MappingProxyType
from typing import NamedTuple

from invariant_clarification.domain.candidates import OracleCandidate
from invariant_clarification.domain.enums import (
    CandidateStatus,
    ClarificationAnswer,
    Verdict,
)
from invariant_clarification.domain.errors import CandidateConflictError, fail
from invariant_clarification.session.records import DistinguishingQuestion

_EXCLUDED_VERDICTS = MappingProxyType(
    {
        ClarificationAnswer.ACCEPT: Verdict.F,
        ClarificationAnswer.REJECT: Verdict.P,
    }
)


class CandidateUpdate(NamedTuple):
    """Candidate state and audit fields from one answer."""

    candidates: tuple[OracleCandidate, ...]
    excluded_ids: tuple[str, ...] = ()
    proposed_id: str | None = None


def _require_new_candidate(
    candidates: tuple[OracleCandidate, ...],
    proposed: OracleCandidate | None,
) -> OracleCandidate:
    """Require a new, active proposal rather than importing a lifecycle decision."""
    if proposed is None:
        fail(ValueError, 'proposed candidate required')
    if any(candidate.candidate_id == proposed.candidate_id for candidate in candidates):
        fail(ValueError, 'unique candidate ID required')
    if proposed.status is not CandidateStatus.ACTIVE:
        fail(ValueError, 'proposed candidate must be active')
    return proposed


def candidates_after_answer(
    candidates: tuple[OracleCandidate, ...],
    question: DistinguishingQuestion,
    answer: ClarificationAnswer,
    proposed_candidate: OracleCandidate | None,
) -> CandidateUpdate:
    """Return candidate state, excluded IDs, and new proposal provenance."""
    if answer is ClarificationAnswer.PROPOSE:
        proposed = _require_new_candidate(candidates, proposed_candidate)
        return CandidateUpdate(
            (*candidates, proposed), proposed_id=proposed.candidate_id
        )
    if proposed_candidate is not None:
        fail(ValueError, 'a candidate requires a proposal answer')
    remaining, excluded_ids = _exclude_contradictory(candidates, question, answer)
    return CandidateUpdate(remaining, excluded_ids)


def _exclude_contradictory(
    candidates: tuple[OracleCandidate, ...],
    question: DistinguishingQuestion,
    answer: ClarificationAnswer,
) -> tuple[tuple[OracleCandidate, ...], tuple[str, ...]]:
    """Return the surviving candidate state and exclusions in evaluation order."""
    verdict = _EXCLUDED_VERDICTS.get(answer)
    if verdict is None:
        return candidates, ()
    excluded = tuple(
        evaluation.candidate_id
        for evaluation in question.evaluations
        if evaluation.verdict is verdict
    )
    excluded_ids = set(excluded)
    if not any(
        candidate.status is CandidateStatus.ACTIVE
        and candidate.candidate_id not in excluded_ids
        for candidate in candidates
    ):
        fail(CandidateConflictError, 'answer excludes every candidate')
    if not excluded:
        return candidates, excluded
    return (
        tuple(
            candidate.with_status(CandidateStatus.EXCLUDED)
            if candidate.candidate_id in excluded_ids
            else candidate
            for candidate in candidates
        ),
        excluded,
    )
