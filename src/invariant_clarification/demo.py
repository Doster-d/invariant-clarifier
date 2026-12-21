"""Reproducible no-LLM control scenario for the deterministic core."""

from __future__ import annotations

from reqstool_python_decorators.decorators.decorators import Requirements

from invariant_clarification.domain.candidates import OracleCandidate, Property
from invariant_clarification.domain.errors import fail
from invariant_clarification.domain.observation import Observation
from invariant_clarification.session import ClarificationSession
from invariant_clarification.session.records import DistinguishingQuestion

DEFAULT_PROJECT_ID = 'kt-02-control-scenario'
DEFAULT_SESSION_ID = 'kt-02-demo'

input_key = 'input'
result_key = 'result'
true_expression = 'true'
scope_name = 'one list operation'


def _candidate(
    candidate_id: str,
    interpretation: str,
    predicate: str,
) -> OracleCandidate:
    return OracleCandidate(
        candidate_id=candidate_id,
        interpretation=interpretation,
        property_revision=1,
        scope=scope_name,
        required_data=(input_key, result_key),
        applicability_expression=true_expression,
        sufficiency_expression=true_expression,
        predicate_expression=predicate,
    )


@Requirements('invariant-clarification:CORE_0002')
def duplicate_removal_session(
    *,
    project_id: str = DEFAULT_PROJECT_ID,
    session_id: str = DEFAULT_SESSION_ID,
) -> tuple[ClarificationSession, DistinguishingQuestion]:
    """Build the duplicate-removal control session and first question.

    Args:
        project_id: Project that owns this control scenario.
        session_id: Namespace for the first and all subsequent question IDs.

    Returns:
        A tuple containing the session and its selected question.

    Example:
        >>> session, question = duplicate_removal_session()
        >>> session.project_id
        'kt-02-control-scenario'
        >>> question.score
        1
    """
    property_spec = Property(
        property_id='deduplicate',
        revision=1,
        description='Remove repeated values',
        scope=scope_name,
        required_data=(input_key, result_key),
    )
    candidates = (
        _candidate('C1', 'Keep one copy of each value', 'result == [1, 2, 3]'),
        _candidate('C2', 'Remove every repeated value', 'result == [1, 3]'),
    )
    session = ClarificationSession(
        project_id=project_id,
        session_id=session_id,
        property_spec=property_spec,
        candidates=candidates,
    )
    question = session.select_question(
        (
            Observation.from_value(
                {input_key: [1, 2, 2, 3], result_key: [1, 2, 3]},
            ),
            Observation.from_value(
                {input_key: [1, 2, 2, 3], result_key: [1, 3]},
            ),
        ),
    )
    if question is None:
        fail(RuntimeError, 'missing question')
    return session, question
