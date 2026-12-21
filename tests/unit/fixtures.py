"""Shared fixtures for deterministic core tests."""

from invariant_clarification.domain.candidates import OracleCandidate, Property
from invariant_clarification.domain.observation import Observation
from invariant_clarification.session import ClarificationSession


def make_property() -> Property:
    """Build the duplicate-removal property."""
    return Property(
        property_id='deduplicate',
        revision=1,
        description='Remove repeated values',
        scope='one list operation',
        required_data=('input', 'result'),
    )


def make_candidate(
    candidate_id: str,
    interpretation: str,
    predicate: str,
) -> OracleCandidate:
    """Build one duplicate-removal candidate."""
    return OracleCandidate(
        candidate_id=candidate_id,
        interpretation=interpretation,
        property_id='deduplicate',
        property_revision=1,
        scope='one list operation',
        required_data=('input', 'result'),
        applicability_expression='true',
        sufficiency_expression='true',
        predicate_expression=predicate,
    )


def make_candidates() -> tuple[OracleCandidate, OracleCandidate]:
    """Build the two duplicate-removal interpretations."""
    return (
        make_candidate('C1', 'Keep one copy of each value', 'result == [1, 2, 3]'),
        make_candidate('C2', 'Remove every repeated value', 'result == [1, 3]'),
    )


def make_observations() -> tuple[Observation, Observation]:
    """Build the finite duplicate-removal observation set."""
    input_key = 'input'
    result_key = 'result'
    return (
        Observation.from_value(
            {input_key: [1, 2, 2, 3], result_key: [1, 2, 3]},
        ),
        Observation.from_value(
            {input_key: [1, 2, 2, 3], result_key: [1, 3]},
        ),
    )


def question_for(session: ClarificationSession):
    """Select and return one required question."""
    question = session.select_question(make_observations())
    if question is None:
        raise AssertionError
    return question


def make_session(
    property_spec: Property,
    candidates: tuple[OracleCandidate, ...],
) -> ClarificationSession:
    """Build a session with stable test identifiers."""
    return ClarificationSession(
        project_id='demo',
        session_id='session-1',
        property_spec=property_spec,
        candidates=candidates,
    )
