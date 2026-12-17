"""Read-only session properties backed by private state attributes."""

from __future__ import annotations

from invariant_clarification.domain.candidates import OracleCandidate, Property
from invariant_clarification.domain.errors import fail
from invariant_clarification.session.records import (
    ApprovedRule,
    ClarificationDecision,
    DistinguishingQuestion,
    EvaluatedObservation,
)


class SessionReferences:
    """Expose source references."""

    _source_references: tuple[str, ...]

    @property
    def source_references(self) -> tuple[str, ...]:
        """Return source references."""
        return self._source_references

    def _set_source_references(self, references: tuple[str, ...]) -> None:
        self._source_references = references

    def _record_source_reference(self, source: str) -> None:
        if source not in self._source_references:
            self._source_references = (*self._source_references, source)


class SessionDecisions(SessionReferences):
    """Expose revision and decision records."""

    _revision: int
    _decisions: tuple[ClarificationDecision, ...]
    _approvals: tuple[ApprovedRule, ...]

    @property
    def revision(self) -> int:
        """Return the current revision."""
        return self._revision

    @property
    def decisions(self) -> tuple[ClarificationDecision, ...]:
        """Return all clarification decisions."""
        return self._decisions

    @property
    def approvals(self) -> tuple[ApprovedRule, ...]:
        """Return all approved rules."""
        return self._approvals

    def _set_revision(self, revision: int) -> None:
        if not isinstance(revision, int) or isinstance(revision, bool) or revision < 0:
            fail(TypeError, 'non-negative revision required')
        self._revision = revision

    def _advance_revision(self) -> None:
        self._revision += 1

    def _set_decisions(self, decisions: tuple[ClarificationDecision, ...]) -> None:
        self._decisions = decisions

    def _set_approvals(self, approvals: tuple[ApprovedRule, ...]) -> None:
        self._approvals = approvals


class SessionQuestions(SessionDecisions):
    """Expose clarification question records."""

    _questions: tuple[DistinguishingQuestion, ...]
    _evaluated_observations: tuple[EvaluatedObservation, ...]
    _current_question: DistinguishingQuestion | None

    @property
    def questions(self) -> tuple[DistinguishingQuestion, ...]:
        """Return all clarification questions."""
        return self._questions

    @property
    def evaluated_observations(self) -> tuple[EvaluatedObservation, ...]:
        """Return all evaluated observations."""
        return self._evaluated_observations

    @property
    def current_question(self) -> DistinguishingQuestion | None:
        """Return the current open question."""
        return self._current_question

    def _set_questions(self, questions: tuple[DistinguishingQuestion, ...]) -> None:
        self._questions = questions

    def _set_evaluated_observations(
        self,
        evaluated: tuple[EvaluatedObservation, ...],
    ) -> None:
        self._evaluated_observations = evaluated

    def _set_current_question(
        self,
        question: DistinguishingQuestion | None,
    ) -> None:
        self._current_question = question


class SessionCandidates(SessionQuestions):
    """Expose candidate state."""

    _candidates: tuple[OracleCandidate, ...]

    @property
    def candidates(self) -> tuple[OracleCandidate, ...]:
        """Return all candidates."""
        return self._candidates

    def _set_candidates(self, candidates: tuple[OracleCandidate, ...]) -> None:
        self._candidates = candidates


class SessionIdentity(SessionCandidates):
    """Expose session identity and property state."""

    _project_id: str
    _session_id: str
    _property_spec: Property

    @property
    def project_id(self) -> str:
        """Return the project identifier."""
        return self._project_id

    @property
    def session_id(self) -> str:
        """Return the session identifier."""
        return self._session_id

    @property
    def property_spec(self) -> Property:
        """Return the disputed property."""
        return self._property_spec

    def _set_property_spec(self, property_spec: Property) -> None:
        self._property_spec = property_spec
