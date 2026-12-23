"""Check which transitions can explain the recorded session history."""

from __future__ import annotations

from collections import OrderedDict
from itertools import chain
from operator import eq
from typing import TYPE_CHECKING

from invariant_clarification.domain.candidates import OracleCandidate
from invariant_clarification.domain.enums import CandidateStatus, ClarificationAnswer
from invariant_clarification.domain.errors import fail
from invariant_clarification.session._selection_history import validate_selection_batch
from invariant_clarification.session.records import (
    ClarificationDecision,
    DistinguishingQuestion,
)
from invariant_clarification.session.replay import proposal_additions

if TYPE_CHECKING:
    from invariant_clarification.session.serialization import SnapshotHistory


def validate_history_links(
    history: SnapshotHistory, candidates: tuple[OracleCandidate, ...]
) -> None:
    """Check persisted transitions before interpreting any legacy proposals."""
    if history.approvals and history.current_question is not None:
        fail(ValueError, 'approved session cannot have an open question')
    _validate_revision(history)
    _validate_sources(history)
    active = _active_at_head(history, candidates)
    _validate_candidate_history(history, candidates, active)


def _validate_revision(history: SnapshotHistory) -> None:
    selections = len(history.questions)
    if history.evaluated_observations and not any(
        entry.score for entry in history.evaluated_observations
    ):
        selections += 1
    resolutions = len(history.decisions) + len(history.approvals)
    if history.revision < selections + resolutions:
        fail(ValueError, 'session revision predates its recorded transitions')


def _validate_sources(history: SnapshotHistory) -> None:
    # Continued legacy sessions can omit an earlier prefix of source evidence.
    references = history.source_references
    if not references:
        return
    allowed = set(references)
    seen: OrderedDict[str, None] = OrderedDict()
    # Prepending a transition makes its source the first occurrence in this suffix.
    for entry in chain(reversed(history.approvals), reversed(history.decisions)):
        if entry.source not in allowed:
            break
        seen[entry.source] = None
        seen.move_to_end(entry.source, last=False)
        complete = len(seen) == len(references)
        if complete and all(map(eq, seen, references)):
            return
    fail(ValueError, 'source references do not match the recorded transitions')


def _active_at_head(
    history: SnapshotHistory, candidates: tuple[OracleCandidate, ...]
) -> set[str]:
    # Approval is its own transition after the last selection or answer.
    selected = history.approvals[0].candidate_id if history.approvals else None
    return {
        candidate.candidate_id
        for candidate in candidates
        if candidate.status is CandidateStatus.ACTIVE
        or candidate.candidate_id == selected
    }


def _validate_candidate_history(
    history: SnapshotHistory, candidates: tuple[OracleCandidate, ...], active: set[str]
) -> None:
    resolved = {
        entry.question_id: entry
        for entry in history.decisions
        if entry.answer is not ClarificationAnswer.DEFER
    }
    proposals = proposal_additions(history.decisions, candidates)
    timeline = _CandidateTimeline(active, _legacy_exclusions(resolved, proposals))
    timeline.validate_batch(history, candidates)
    for question in reversed(history.questions):
        decision = resolved.get(question.question_id)
        if decision is not None:
            timeline.reverse_resolution(decision, proposals)
        timeline.reverse_question(question)


def _legacy_exclusions(
    resolved: dict[str, ClarificationDecision], proposals: dict[str, OracleCandidate]
) -> set[str]:
    # Restoring a historical proposal can make it ineligible without fabricating
    # an exclusion decision. Later snapshots can record the resulting status.
    accounted = {
        candidate_id
        for entry in resolved.values()
        for candidate_id in entry.excluded_candidate_ids
    }
    return {
        candidate.candidate_id
        for question_id, candidate in proposals.items()
        if resolved[question_id].property_spec is None
        and candidate.status is CandidateStatus.EXCLUDED
        and candidate.candidate_id not in accounted
    }


class _CandidateTimeline:
    """Track eligibility while rewinding the saved selection/answer sequence."""

    def __init__(self, active: set[str], possibly_excluded: set[str]) -> None:
        self._active = active
        self._possibly_excluded = possibly_excluded

    def validate_batch(
        self, history: SnapshotHistory, candidates: tuple[OracleCandidate, ...]
    ) -> None:
        """Check the latest batch against the eligibility before approval."""
        validate_selection_batch(
            history, candidates, self._active, self._possibly_excluded
        )

    def reverse_question(self, question: DistinguishingQuestion) -> None:
        """Recover the candidate set that was eligible for this selection."""
        evaluated = {entry.candidate_id for entry in question.evaluations}
        if (
            not self._active <= evaluated
            or not (evaluated - self._active) <= self._possibly_excluded
        ):
            fail(
                ValueError,
                'question evaluations do not match active candidates at selection',
            )
        self._active.update(evaluated)

    def reverse_resolution(
        self,
        decision: ClarificationDecision,
        proposals: dict[str, OracleCandidate],
    ) -> None:
        """Undo the candidate effects of one resolving answer."""
        if decision.answer is ClarificationAnswer.PROPOSE:
            added = proposals[decision.question_id].candidate_id
            self._reverse_proposal(decision, added)
            return
        if not self._active.isdisjoint(decision.excluded_candidate_ids):
            fail(ValueError, 'candidate already excluded by an earlier decision')
        self._active.update(decision.excluded_candidate_ids)

    def _reverse_proposal(self, decision: ClarificationDecision, added: str) -> None:
        if decision.proposed_candidate_id not in (None, added):
            fail(ValueError, 'proposal candidate does not match its introduction order')
        if decision.conflicting_question_id is None:
            if added not in self._active and added not in self._possibly_excluded:
                fail(
                    ValueError, 'proposal without conflict requires an active candidate'
                )
        elif decision.excluded_candidate_ids != (added,) or added in self._active:
            fail(ValueError, 'excluded proposal does not match its conflict')
        self._active.discard(added)
        self._possibly_excluded.discard(added)
