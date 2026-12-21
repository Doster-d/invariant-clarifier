"""Deterministic observation scoring and question selection."""

from __future__ import annotations

import json

from reqstool_python_decorators.decorators.decorators import Requirements

from invariant_clarification.domain.candidates import OracleCandidate
from invariant_clarification.domain.enums import CandidateStatus, Verdict
from invariant_clarification.domain.errors import CandidateConflictError, fail
from invariant_clarification.domain.frozen import mutable_json
from invariant_clarification.domain.observation import Observation
from invariant_clarification.oracle.evaluator import evaluate_candidate
from invariant_clarification.session.binding import require_unique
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


def score(evaluations: tuple) -> int:
    """Score the positive and negative split in one evaluation set."""
    positive = sum(entry.verdict is Verdict.P for entry in evaluations)
    negative = sum(entry.verdict is Verdict.F for entry in evaluations)
    return min(positive, negative)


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


def select_from_evaluated(  # noqa: WPS210
    evaluated: tuple[EvaluatedObservation, ...],
) -> DistinguishingQuestion | None:
    """Select the highest-scoring distinguishing observation."""
    best: tuple[tuple[int, tuple[int, str], int], EvaluatedObservation] | None = None
    for observation_index, evaluated_item in enumerate(evaluated):
        item_score = score(evaluated_item.evaluations)
        if item_score == 0:
            continue
        ranked = (
            -item_score,
            complexity_key(evaluated_item.observation),
            observation_index,
        )
        if best is None or ranked < best[0]:
            best = (ranked, evaluated_item)
    if best is None:
        return None
    ranked, selected = best
    return DistinguishingQuestion(
        question_id='pending',
        observation=selected.observation,
        evaluations=selected.evaluations,
        score=-ranked[0],
    )


@Requirements('invariant-clarification:CORE_0002')
def select_distinguishing_question(
    candidates: tuple[OracleCandidate, ...],
    observations: tuple[Observation, ...],
) -> DistinguishingQuestion | None:
    """Select the highest-scoring distinguishing observation."""
    evaluated = evaluate_observations(candidates, observations)
    return select_from_evaluated(evaluated)
