"""Bind interpretations and decisions to the one open property of a session."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import TYPE_CHECKING

from invariant_clarification.domain.candidates import OracleCandidate, Property
from invariant_clarification.domain.enums import CandidateStatus, PropertyStatus
from invariant_clarification.domain.errors import CandidateConflictError, fail
from invariant_clarification.session.records import ClarificationDecision
from invariant_clarification.session.replay import validate_conflicts

if TYPE_CHECKING:
    from invariant_clarification.session.aggregate import ClarificationSession


def _check_candidate(candidate: OracleCandidate, property_spec: Property) -> None:
    if candidate.property_id not in (None, property_spec.property_id):
        fail(ValueError, 'candidate belongs to another property')
    revision = property_spec.revision
    if property_spec.status is PropertyStatus.APPROVED:
        revision -= 1
    if candidate.property_revision != revision:
        fail(ValueError, 'candidate property revision mismatch')


def bind_candidate(
    candidate: OracleCandidate, property_spec: Property
) -> OracleCandidate:
    """Assign a local candidate once. Never move a bound one to another property."""
    _check_candidate(candidate, property_spec)
    if candidate.property_id is None:
        return replace(candidate, property_id=property_spec.property_id)
    return candidate


def require_unique(candidates: Sequence[OracleCandidate]) -> None:
    """Reject ambiguous identities even when candidate predicates differ."""
    if len({candidate.candidate_id for candidate in candidates}) != len(candidates):
        fail(ValueError, 'unique candidate IDs required')


def _require_candidates(candidates: Sequence[OracleCandidate]) -> None:
    if not candidates:
        fail(ValueError, 'candidates required')
    require_unique(candidates)


def session_candidates(
    candidates: Sequence[OracleCandidate], property_spec: Property
) -> tuple[OracleCandidate, ...]:
    """Check identity and uniqueness before the first question."""
    _require_candidates(candidates)
    if not any(candidate.status is CandidateStatus.ACTIVE for candidate in candidates):
        fail(CandidateConflictError, 'an open property requires an active candidate')
    return tuple(bind_candidate(candidate, property_spec) for candidate in candidates)


def validate_history(
    property_spec: Property,
    candidates: tuple[OracleCandidate, ...],
    decisions: tuple[ClarificationDecision, ...],
) -> None:
    """Validate earlier context without adding fields absent from legacy records."""
    _require_candidates(candidates)
    for candidate in candidates:
        _check_candidate(candidate, property_spec)
    validate_conflicts(decisions)
    original = property_spec if property_spec.status is PropertyStatus.OPEN else None
    for decision in decisions:
        context = decision.property_spec
        if context is None:
            continue
        if original is None:
            original = replace(
                property_spec,
                status=PropertyStatus.OPEN,
                revision=property_spec.revision - 1,
                scope=context.scope,
            )
        if context != original:
            fail(ValueError, 'decision property does not match the session')


def validate_open_candidates(session: ClarificationSession) -> None:
    """Keep conflicted questions readable so a new proposal can resolve them."""
    question = session.current_question
    if session.approvals or question is None:
        return
    active = session.active_candidates
    if not active:
        # An unresolved conflict retains the original question as evidence.
        return
    evaluated = tuple(entry.candidate_id for entry in question.evaluations)
    if evaluated != tuple(entry.candidate_id for entry in active):
        fail(ValueError, 'question evaluations do not match active candidates')
