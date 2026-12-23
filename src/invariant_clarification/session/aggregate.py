"""State and transitions for one clarification session."""

from __future__ import annotations

from collections.abc import Sequence
from copy import copy
from dataclasses import replace
from operator import attrgetter
from typing import Self
from uuid import uuid4

from reqstool_python_decorators.decorators.decorators import Requirements

from invariant_clarification.domain import (
    OracleCandidate,
    Property,
    enums,
    errors,
    observation,
    types,
    validation,
)
from invariant_clarification.session import (
    answers,
    approval,
    binding,
    records,
    replay,
    selection,
    selection_ops,
    serialization,
)
from invariant_clarification.session._history_links import validate_history_links
from invariant_clarification.session.properties import ReadOnly

type SessionField[Field] = ReadOnly[ClarificationSession, Field]
type CandidateSet = tuple[OracleCandidate, ...]


class ClarificationSession:
    """Own mutable session state and expose its immutable records."""

    project_id: SessionField[str] = ReadOnly(attrgetter('_project_id'))
    session_id: SessionField[str] = ReadOnly(attrgetter('_session_id'))
    property_spec: SessionField[Property] = ReadOnly(
        attrgetter('_property_spec'),
    )
    candidates: SessionField[CandidateSet] = ReadOnly(attrgetter('_candidates'))
    active_candidates: SessionField[CandidateSet] = ReadOnly(
        lambda session: selection.active_candidates(session.candidates),
    )
    questions: SessionField[tuple[records.DistinguishingQuestion, ...]] = ReadOnly(
        attrgetter('_questions'),
    )
    current_question: SessionField[records.DistinguishingQuestion | None] = ReadOnly(
        attrgetter('_current_question'),
    )
    evaluated_observations: SessionField[tuple[records.EvaluatedObservation, ...]] = (
        ReadOnly(attrgetter('_evaluated_observations'))
    )
    decisions: SessionField[tuple[records.ClarificationDecision, ...]] = ReadOnly(
        attrgetter('_decisions'),
    )
    approvals: SessionField[tuple[records.ApprovedRule, ...]] = ReadOnly(
        attrgetter('_approvals'),
    )
    source_references: SessionField[tuple[str, ...]] = ReadOnly(
        attrgetter('_source_references'),
    )
    revision: SessionField[int] = ReadOnly(attrgetter('_revision'))

    recorded_candidates: SessionField[CandidateSet] = ReadOnly(
        attrgetter('_recorded_candidates'),
    )
    to_dict = serialization.encode_snapshot

    def __init__(
        self,
        *,
        project_id: str,
        session_id: str,
        property_spec: Property,
        candidates: Sequence[OracleCandidate],
    ) -> None:
        """Create an open session with no clarification history."""
        if property_spec.status is enums.PropertyStatus.APPROVED:
            errors.fail(ValueError, 'approved property requires stored history')
        self._project_id = validation.required_string(project_id, 'project_id')
        self._session_id = validation.required_string(session_id, 'session_id')
        self._property_spec = property_spec
        self._candidates = binding.session_candidates(candidates, property_spec)
        self._recorded_candidates = self._candidates
        self._revision = 0
        self._questions: tuple[records.DistinguishingQuestion, ...] = ()
        self._evaluated_observations: tuple[records.EvaluatedObservation, ...] = ()
        self._decisions: tuple[records.ClarificationDecision, ...] = ()
        self._approvals: tuple[records.ApprovedRule, ...] = ()
        self._source_references: tuple[str, ...] = ()
        self._current_question: records.DistinguishingQuestion | None = None

    @classmethod
    def from_dict(cls, source: types.JsonObject) -> Self:
        """Restore a snapshot, retaining historical questions even after approval."""
        session = object.__new__(cls)
        session._project_id = validation.required_string(
            source.get('project_id'), 'project_id'
        )
        session._session_id = validation.required_string(
            source.get('session_id'), 'session_id'
        )
        property_spec, candidates = serialization.decode_rules(source)
        session._property_spec = property_spec
        session._candidates = candidates
        history = serialization.decode_history(source, session._candidates)
        binding.validate_history(
            session._property_spec, session._candidates, history.decisions
        )
        approval.validate_restored_approval(
            session._property_spec,
            session._candidates,
            history.decisions,
            history.approvals,
        )
        validate_history_links(history, session._candidates)
        session._revision = history.revision
        session._questions = history.questions
        session._evaluated_observations = history.evaluated_observations
        session._decisions = history.decisions
        session._approvals = history.approvals
        session._source_references = history.source_references
        session._current_question = history.current_question
        session._recorded_candidates = session._candidates
        session._candidates = replay.restored_candidates(session)
        return session

    def draft(self) -> Self:
        """Create an independent session sharing the current immutable records."""
        return copy(self)

    def advance_revision(self) -> None:
        """Advance only the session revision for an artifact-only transition."""
        self._revision += 1

    @Requirements(
        'invariant-clarification:CORE_0002',
        'invariant-clarification:CORE_APP_0002',
    )
    def select_question(
        self,
        observations: tuple[observation.Observation, ...],
    ) -> records.DistinguishingQuestion | None:
        """Record evaluations and advance the revision even without a split.

        Return an already-open question without evaluating or changing state.
        """
        _require_clarifiable(self._property_spec)
        if self._current_question is not None:
            return self._current_question
        evaluated = selection.evaluate_observations(self._candidates, observations)
        self._evaluated_observations = evaluated
        selected = selection.select_from_evaluated(evaluated)
        self._recorded_candidates = self._candidates
        if selected is not None:
            selected = selection_ops.identify_question(
                selected, self._session_id, len(self._questions)
            )
            self._questions = (*self._questions, selected)
            self._current_question = selected
        self.advance_revision()
        return selected

    @Requirements(
        'invariant-clarification:CORE_0003',
        'invariant-clarification:CORE_APP_0002.3',
    )
    def apply_answer(
        self,
        question_id: str,
        answer: enums.ClarificationAnswer,
        *,
        source: str = 'user',
        basis: str = 'selected observation',
        proposed_candidate: OracleCandidate | None = None,
    ) -> records.ClarificationDecision:
        """Record an answer before approval; only defer leaves the question open."""
        if not isinstance(answer, enums.ClarificationAnswer):
            errors.fail(TypeError, 'answer type required')
        _require_clarifiable(self._property_spec)
        question = _required_question(self._questions, question_id)
        if not question.open:
            errors.fail(ValueError, 'question already resolved')
        validation.required_string(source, 'source')
        validation.required_string(basis, 'basis')
        candidate_update = answers.candidates_after_answer(
            self,
            question,
            answer,
            proposed_candidate,
        )
        decision = records.ClarificationDecision(
            question_id=question_id,
            answer=answer,
            source=source,
            basis=basis,
            excluded_candidate_ids=candidate_update.excluded_ids,
            proposed_candidate_id=candidate_update.proposed_id,
            property_spec=self._property_spec,
            conflicting_question_id=candidate_update.conflicting_question_id,
        )
        self._candidates = candidate_update.candidates
        self._decisions = (*self._decisions, decision)
        if answer is not enums.ClarificationAnswer.DEFER:
            self._recorded_candidates = self._candidates
            self._questions = selection_ops.close_question(self._questions, question_id)
            self._current_question = None
        self.advance_revision()
        self._source_references = _with_source_reference(
            self._source_references, source
        )
        return decision

    @Requirements('invariant-clarification:CORE_0004')
    def approve_rule(
        self,
        *,
        candidate_id: str,
        scope: str,
        source: str,
        basis: str,
        question_id: str,
    ) -> records.ApprovedRule:
        """Approve an active candidate once no clarification question is open."""
        validation.required_string(scope, 'scope')
        validation.required_string(source, 'source')
        validation.required_string(basis, 'basis')
        if self._property_spec.status is enums.PropertyStatus.APPROVED:
            errors.fail(ValueError, 'property already approved')
        selected = approval.require_active_candidate(self._candidates, candidate_id)
        question = _required_question(self._questions, question_id)
        if question.open or self._current_question is not None:
            errors.fail(ValueError, 'resolved question required')
        approved_rule = records.ApprovedRule(
            candidate_id=candidate_id,
            rule=selected.interpretation,
            property_revision=self._property_spec.revision + 1,
            scope=scope,
            source=source,
            basis=basis,
            question_id=question_id,
            observation=question.observation,
        )
        self._property_spec = replace(
            self._property_spec,
            revision=approved_rule.property_revision,
            scope=scope,
            status=enums.PropertyStatus.APPROVED,
        )
        self._approvals = (*self._approvals, approved_rule)
        self._candidates = tuple(
            candidate.with_status(enums.CandidateStatus.SELECTED)
            if candidate is selected
            else candidate
            for candidate in self._candidates
        )
        self._recorded_candidates = self._candidates
        self.advance_revision()
        self._source_references = _with_source_reference(
            self._source_references, source
        )
        return approved_rule


def _require_clarifiable(property_spec: Property) -> None:
    if property_spec.status is enums.PropertyStatus.APPROVED:
        errors.fail(ValueError, 'approved property cannot be clarified')


def _required_question(
    questions: tuple[records.DistinguishingQuestion, ...],
    question_id: str,
) -> records.DistinguishingQuestion:
    question = selection_ops.find_question(questions, question_id)
    if question is None:
        errors.fail(ValueError, f'unknown question {question_id}')
    return question


def _with_source_reference(references: tuple[str, ...], source: str) -> tuple[str, ...]:
    return references if source in references else (*references, source)


def new_session_id() -> str:
    """Generate a random UUID string for a new session."""
    return str(uuid4())
