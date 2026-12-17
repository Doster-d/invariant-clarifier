"""Rule approval operation for clarification sessions."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from invariant_clarification.session.aggregate import ClarificationSession

from dataclasses import replace

from reqstool_python_decorators.decorators.decorators import Requirements

from invariant_clarification.domain.enums import CandidateStatus, PropertyStatus
from invariant_clarification.domain.errors import fail
from invariant_clarification.models import OracleCandidate
from invariant_clarification.session.records import ApprovedRule


def _text(candidate: object, name: str) -> str:
    if not isinstance(candidate, str) or not candidate:
        fail(ValueError, f'{name} required')
    return candidate


class ApprovalMixin:
    """Approve a resolved candidate as a new property revision."""

    @Requirements('invariant-clarification:CORE_0004')
    def approve_rule(  # noqa: WPS210
        self: ClarificationSession,
        *,
        candidate_id: str,
        scope: str,
        source: str,
        basis: str,
        question_id: str,
    ) -> ApprovedRule:
        """Approve a rule as a new property revision."""
        scope = _text(scope, 'scope')
        source = _text(source, 'source')
        basis = _text(basis, 'basis')
        if self.property_spec.status is PropertyStatus.APPROVED:
            fail(ValueError, 'property already approved')
        candidate = self._active_candidate(candidate_id)
        question = self._question(question_id)
        if question.open:
            fail(ValueError, 'resolved question required')
        if not any(decision.question_id == question_id for decision in self.decisions):
            fail(ValueError, 'decision required')
        approval = ApprovedRule(
            candidate_id=candidate_id,
            rule=candidate.interpretation,
            property_revision=self.property_spec.revision + 1,
            scope=scope,
            source=source,
            basis=basis,
            question_id=question_id,
            observation=question.observation,
        )
        self._set_property_spec(
            replace(
                self.property_spec,
                revision=approval.property_revision,
                scope=scope,
                status=PropertyStatus.APPROVED,
            )
        )
        self._set_approvals((*self.approvals, approval))
        self._set_candidates(
            tuple(
                candidate.with_status(CandidateStatus.SELECTED)
                if candidate.candidate_id == candidate_id
                else candidate
                for candidate in self.candidates
            )
        )
        self._advance_revision()
        self._record_source_reference(source)
        return approval

    def _active_candidate(
        self: ClarificationSession,
        candidate_id: str,
    ) -> OracleCandidate:
        candidate = next(
            (
                candidate
                for candidate in self.candidates
                if candidate.candidate_id == candidate_id
                and candidate.status is CandidateStatus.ACTIVE
            ),
            None,
        )
        if candidate is None:
            fail(ValueError, 'active candidate required')
        return candidate
