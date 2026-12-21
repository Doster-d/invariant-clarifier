"""Candidate eligibility and persisted evidence for explicit rule approval."""

from invariant_clarification.domain.candidates import OracleCandidate, Property
from invariant_clarification.domain.enums import CandidateStatus, PropertyStatus
from invariant_clarification.domain.errors import fail
from invariant_clarification.session.records import ApprovedRule, ClarificationDecision


def require_active_candidate(
    candidates: tuple[OracleCandidate, ...],
    candidate_id: str,
) -> OracleCandidate:
    """Find the requested candidate only if it can still be approved."""
    for candidate in candidates:
        if (
            candidate.candidate_id == candidate_id
            and candidate.status is CandidateStatus.ACTIVE
        ):
            return candidate
    return fail(ValueError, 'active candidate required')


def validate_restored_approval(
    property_spec: Property,
    candidates: tuple[OracleCandidate, ...],
    decisions: tuple[ClarificationDecision, ...],
    approvals: tuple[ApprovedRule, ...],
) -> None:
    """Keep the saved approval bound to the property and its eligible candidate."""
    expected_count = 1 if property_spec.status is PropertyStatus.APPROVED else 0
    if len(approvals) != expected_count:
        fail(ValueError, 'approval history does not match the property status')
    if not approvals:
        _validate_exclusions(candidates, decisions, approvals)
        return
    saved = approvals[0]
    if (saved.property_revision, saved.scope) != (
        property_spec.revision,
        property_spec.scope,
    ):
        fail(ValueError, 'approval does not match the property revision and scope')
    _validate_selected_rule(saved, candidates)
    _validate_exclusions(candidates, decisions, approvals)


def _validate_exclusions(
    candidates: tuple[OracleCandidate, ...],
    decisions: tuple[ClarificationDecision, ...],
    approvals: tuple[ApprovedRule, ...],
) -> None:
    excluded = {
        candidate.candidate_id
        for candidate in candidates
        if candidate.status is CandidateStatus.EXCLUDED
    }
    for decision in decisions:
        if approvals and approvals[0].candidate_id in decision.excluded_candidate_ids:
            fail(ValueError, 'approval candidate was excluded by a decision')
        if not excluded.issuperset(decision.excluded_candidate_ids):
            fail(ValueError, 'excluded candidate status does not match the decision')


def _validate_selected_rule(
    saved: ApprovedRule,
    candidates: tuple[OracleCandidate, ...],
) -> None:
    selected = next(
        (
            candidate
            for candidate in candidates
            if candidate.candidate_id == saved.candidate_id
            and candidate.status is CandidateStatus.SELECTED
        ),
        None,
    )
    if selected is None:
        fail(ValueError, 'approval candidate must be selected')
    if saved.rule != selected.interpretation:
        fail(ValueError, 'approval rule does not match the selected candidate')
