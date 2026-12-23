"""Deterministic observation scoring and question selection."""

from __future__ import annotations

import json

from reqstool_python_decorators.decorators.decorators import Requirements

from invariant_clarification.domain.candidates import OracleCandidate
from invariant_clarification.domain.enums import CandidateStatus
from invariant_clarification.domain.errors import CandidateConflictError, fail
from invariant_clarification.domain.frozen import mutable_json
from invariant_clarification.domain.observation import Observation
from invariant_clarification.oracle.evaluator import evaluate_candidate
from invariant_clarification.session.binding import require_unique
from invariant_clarification.session.record_payload import score
from invariant_clarification.session.records import (
    DistinguishingQuestion,
    EvaluatedObservation,
)


def active_candidates(
    candidates: tuple[OracleCandidate, ...],
) -> tuple[OracleCandidate, ...]:
    """Return candidates that can still participate in clarification."""
    return tuple(
        candidate
        for candidate in candidates
        if candidate.status is CandidateStatus.ACTIVE
    )


def complexity_key(observation: Observation) -> tuple[int, str]:
    """Return a stable complexity key for an observation."""
    serialized = json.dumps(
        mutable_json(observation.value),
        sort_keys=True,
        separators=(',', ':'),
    )
    return len(serialized), serialized


def evaluate_one(
    candidates: tuple[OracleCandidate, ...],
    observation: Observation,
) -> EvaluatedObservation:
    """Evaluate one observation against the already-filtered active candidates."""
    evaluations = tuple(
        evaluate_candidate(candidate, observation) for candidate in candidates
    )
    return EvaluatedObservation(
        observation=observation,
        evaluations=evaluations,
        score=score(evaluations),
    )


@Requirements('invariant-clarification:CORE_0002')
def evaluate_observations(
    candidates: tuple[OracleCandidate, ...],
    observations: tuple[Observation, ...],
) -> tuple[EvaluatedObservation, ...]:
    """Evaluate the finite observation set against the active candidates."""
    active = active_candidates(candidates)
    if not active:
        fail(CandidateConflictError, 'selection requires an active candidate')
    require_unique(active)
    if len({entry.property_revision for entry in active}) > 1:
        fail(ValueError, 'cannot compare different property revisions')
    if len({entry.property_id for entry in active if entry.property_id}) > 1:
        fail(ValueError, 'cannot compare different property IDs')
    return tuple(evaluate_one(active, observation) for observation in observations)


@Requirements('invariant-clarification:CORE_APP_0002.2')
def select_from_evaluated(
    evaluated: tuple[EvaluatedObservation, ...],
) -> DistinguishingQuestion | None:
    """Select the highest-scoring distinguishing observation."""
    selected = min(
        (record for record in evaluated if record.score),
        key=lambda record: (-record.score, complexity_key(record.observation)),
        default=None,
    )
    if selected is None:
        return None
    return DistinguishingQuestion(
        question_id='pending',
        observation=selected.observation,
        evaluations=selected.evaluations,
        score=selected.score,
    )


@Requirements('invariant-clarification:CORE_0002')
def select_distinguishing_question(
    candidates: tuple[OracleCandidate, ...],
    observations: tuple[Observation, ...],
) -> DistinguishingQuestion | None:
    """Select the highest-scoring distinguishing observation."""
    evaluated = evaluate_observations(candidates, observations)
    return select_from_evaluated(evaluated)
