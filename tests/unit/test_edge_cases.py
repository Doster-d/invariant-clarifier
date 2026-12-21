"""Cover invalid boundaries and error classifications."""
# flake8: noqa: WPS202

from typing import cast

import pytest
from tests.unit.fixtures import make_candidate, make_observations, make_property

from invariant_clarification.domain.candidates import OracleCandidate, Property
from invariant_clarification.domain.enums import (
    CandidateStatus,
    PropertyStatus,
    Verdict,
)
from invariant_clarification.domain.errors import InvalidObservationError
from invariant_clarification.domain.evaluation import Evaluation
from invariant_clarification.domain.frozen import frozen_sequence
from invariant_clarification.domain.observation import Observation
from invariant_clarification.oracle.evaluator import evaluate_candidate
from invariant_clarification.session import ClarificationSession

INVALID_ROOT = cast(dict[str, object], cast(object, None))
CANDIDATE_ID = 'C1'
INPUT_KEY = 'input'
RULE_TEXT = 'rule'
RESULT_KEY = 'result'
SCOPE_TEXT = 'scope'
TRUE_EXPRESSION = 'true'
_INVALID_JSON_VALUES = (
    {1: 'non-string key'},
    float('nan'),
    float('inf'),
    object(),
    b'bytes',
    bytearray(b'bytes'),
    memoryview(b'bytes'),
)


@pytest.mark.parametrize('bad_value', _INVALID_JSON_VALUES)
def test_observation_rejects_invalid_json_values(bad_value: object) -> None:
    """Reject values outside the JSON observation contract."""
    with pytest.raises(InvalidObservationError, match='JSON-compatible'):
        Observation.from_value({RESULT_KEY: bad_value})


def test_observation_rejects_cycles_through_arrays() -> None:
    """Report a typed validation error when a nested array points to its parent."""
    entries: list[object] = []
    observation = {RESULT_KEY: entries}
    entries.append(observation)

    with pytest.raises(InvalidObservationError, match='cyclic'):
        Observation.from_value(observation)


def test_observation_accepts_shared_containers() -> None:
    """Keep both occurrences when a JSON container is shared but not cyclic."""
    shared = {'count': [1]}
    observation = Observation.from_value({INPUT_KEY: shared, RESULT_KEY: shared})
    shared['count'].append(2)

    assert observation.to_dict() == {
        INPUT_KEY: {'count': [1]},
        RESULT_KEY: {'count': [1]},
    }


def test_observation_accepts_immutable_sequences() -> None:
    """Accept immutable sequences at the JSON observation boundary."""
    observation = Observation.from_value(
        {RESULT_KEY: frozen_sequence((1, 2))},
    )

    assert observation.to_dict() == {RESULT_KEY: [1, 2]}


def test_observation_requires_an_object() -> None:
    """Reject a scalar at the observation root."""
    with pytest.raises(TypeError, match='object'):
        Observation.from_value(INVALID_ROOT)


def test_evaluation_rejects_bad_fields() -> None:
    """Reject malformed evaluation result fields."""
    with pytest.raises(TypeError, match='verdict'):
        Evaluation.from_dict({'candidate_id': CANDIDATE_ID})
    with pytest.raises(TypeError, match='applicable'):
        Evaluation.from_dict(
            {
                'candidate_id': CANDIDATE_ID,
                'verdict': Verdict.P.value,
                'applicable': 'yes',
            },
        )
    with pytest.raises(TypeError, match='sufficient'):
        Evaluation.from_dict(
            {
                'candidate_id': CANDIDATE_ID,
                'verdict': Verdict.P.value,
                'sufficient': 'yes',
            },
        )


def test_session_copies_candidate_sequence() -> None:
    """Keep caller-owned candidate collections outside session state."""
    candidate = make_candidate(CANDIDATE_ID, RULE_TEXT, 'result == [1]')
    candidates = [candidate]
    session = ClarificationSession(
        project_id='demo',
        session_id='session-1',
        property_spec=make_property(),
        candidates=cast(tuple[OracleCandidate, ...], candidates),
    )

    candidates.clear()

    assert session.candidates == (candidate,)


def test_session_requires_unique_candidates() -> None:
    """Reject empty and duplicate candidate collections."""
    candidate = make_candidate(CANDIDATE_ID, RULE_TEXT, 'result == [1]')
    with pytest.raises(ValueError, match='candidates required'):
        ClarificationSession(
            project_id='demo',
            session_id='session-1',
            property_spec=make_property(),
            candidates=(),
        )
    with pytest.raises(ValueError, match='unique candidate IDs'):
        ClarificationSession(
            project_id='demo',
            session_id='session-1',
            property_spec=make_property(),
            candidates=(candidate, candidate),
        )


def test_rejects_invalid_statuses() -> None:
    """Reject status values that are not domain enums."""
    with pytest.raises(TypeError, match='property status'):
        Property(
            property_id='property',
            revision=1,
            description='description',
            scope=SCOPE_TEXT,
            required_data=(INPUT_KEY,),
            status=cast(PropertyStatus, cast(object, 'open')),
        )
    with pytest.raises(TypeError, match='candidate status'):
        OracleCandidate(
            candidate_id=CANDIDATE_ID,
            interpretation=RULE_TEXT,
            property_revision=1,
            scope=SCOPE_TEXT,
            required_data=(INPUT_KEY,),
            applicability_expression=TRUE_EXPRESSION,
            sufficiency_expression=TRUE_EXPRESSION,
            predicate_expression=TRUE_EXPRESSION,
            status=cast(CandidateStatus, cast(object, 'active')),
        )


def test_cel_precondition_errors() -> None:
    """Classify applicability and sufficiency failures as ERROR."""
    observation = make_observations()[0]
    bad_applicability = OracleCandidate(
        candidate_id=CANDIDATE_ID,
        interpretation=RULE_TEXT,
        property_revision=1,
        scope=SCOPE_TEXT,
        required_data=(INPUT_KEY, RESULT_KEY),
        applicability_expression='result ==',
        sufficiency_expression=TRUE_EXPRESSION,
        predicate_expression=TRUE_EXPRESSION,
    )
    bad_sufficiency = OracleCandidate(
        candidate_id=CANDIDATE_ID,
        interpretation=RULE_TEXT,
        property_revision=1,
        scope=SCOPE_TEXT,
        required_data=(INPUT_KEY, RESULT_KEY),
        applicability_expression=TRUE_EXPRESSION,
        sufficiency_expression='result ==',
        predicate_expression=TRUE_EXPRESSION,
    )

    assert evaluate_candidate(bad_applicability, observation).verdict is Verdict.ERROR
    assert evaluate_candidate(bad_sufficiency, observation).verdict is Verdict.ERROR
