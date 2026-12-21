"""Verify the typed deterministic-core domain model."""

from typing import cast

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.unit.fixtures import make_candidates, make_property, make_session

from invariant_clarification.domain.candidates import OracleCandidate, Property
from invariant_clarification.domain.errors import InvalidObservationError
from invariant_clarification.domain.evaluation import CommonOracleResult
from invariant_clarification.domain.frozen import FrozenDict, FrozenList
from invariant_clarification.domain.observation import Observation
from invariant_clarification.domain.types import JsonValue
from invariant_clarification.result import validate_common_oracle_result

input_key = 'input'
result_key = 'result'
true_expression = 'true'


@SVCs('invariant-clarification:SVC_CORE_0001')  # noqa: WPS226
def test_observation_json_boundary() -> None:
    """Keep observations limited to JSON-compatible values."""
    observation = Observation.from_value(
        {input_key: [1, 2, 2, 3], result_key: [1, 2, 3]},
    )

    assert observation.value[result_key] == [1, 2, 3]

    with pytest.raises(InvalidObservationError, match='JSON-compatible'):
        Observation.from_value({input_key: {1, 2}})


@SVCs('invariant-clarification:SVC_CORE_0001')
def test_observation_immutable() -> None:  # noqa: WPS204
    """Prevent callers from changing a stored observation in place."""
    observation = Observation.from_value({result_key: [1, 2, 3]})
    observed_items = observation.value[result_key]

    with pytest.raises(TypeError):  # noqa: WPS204
        cast(list[int], observed_items).append(4)
    with pytest.raises(TypeError, match='immutable JSON value'):
        cast(list[int], observed_items)[0] = 4
    with pytest.raises(TypeError):
        list.__setitem__(
            cast(list[int], observed_items),
            0,
            4,
        )

    with pytest.raises(TypeError):
        cast(dict[str, object], observation.value)[result_key] = [4]

    with pytest.raises(TypeError):
        dict.__setitem__(
            cast(dict[str, object], observation.value),
            result_key,
            [4],
        )

    with pytest.raises(TypeError):
        cast(
            list[int],
            cast(object, cast(FrozenList, observed_items)._items),  # noqa: SLF001
        )[0] = 4

    with pytest.raises(TypeError):
        cast(
            dict[str, object],
            cast(object, cast(FrozenDict, observation.value)._items),  # noqa: SLF001
        )[result_key] = [4]

    assert cast(FrozenList, observed_items) == [1, 2, 3]
    with pytest.raises(TypeError):
        hash(cast(FrozenList, observation.value[result_key]))
    with pytest.raises(TypeError):
        hash(cast(FrozenDict, observation.value))


@SVCs('invariant-clarification:SVC_CORE_0001')
def test_property_candidate_fields() -> None:
    """Keep property and candidate references explicit and immutable."""
    property_spec = Property(
        property_id='deduplicate',
        revision=1,
        description='Remove repeated values',
        scope='one list operation',
        required_data=(input_key, result_key),
    )
    candidate = OracleCandidate(
        candidate_id='C1',
        interpretation='Keep one copy of each value',
        property_revision=1,
        scope='one list operation',
        required_data=(input_key, result_key),
        applicability_expression=true_expression,
        sufficiency_expression=true_expression,
        predicate_expression='result == [1, 2, 3]',
    )

    assert property_spec.required_data == (input_key, result_key)
    assert candidate.property_revision == property_spec.revision
    assert candidate.status.value == 'active'


@SVCs('invariant-clarification:SVC_CORE_0006')
def test_common_result_round_trip() -> None:
    """Preserve the common result format used by all experiment modes."""
    common_result = CommonOracleResult(
        observation_schema={'type': 'object'},
        cel_oracle='result == [1, 2, 3]',
        applicability=true_expression,
        data_sufficiency=true_expression,
        pytest_wrapper='test_generated_observation',
        run_metadata={'mode': 'A', 'version': '0.1.0'},
    )

    restored = validate_common_oracle_result(common_result.to_dict())

    assert restored == common_result


@SVCs('invariant-clarification:SVC_CORE_0006')
def test_common_result_rejects_non_mapping() -> None:
    """Reject input that cannot contain the common result fields."""
    with pytest.raises(TypeError, match='mapping'):
        validate_common_oracle_result(object())


@SVCs('invariant-clarification:SVC_CORE_0001')
def test_session_state_is_read_only() -> None:
    """Keep aggregate state behind validated session operations."""
    session = make_session(make_property(), make_candidates())

    with pytest.raises(AttributeError):
        setattr(session, 'revision', 7)  # noqa: B010
    with pytest.raises(AttributeError):
        setattr(session, 'candidates', ())  # noqa: B010
    with pytest.raises(AttributeError):
        setattr(session, 'session_id', 'other')  # noqa: B010

    snapshot = cast(dict[str, JsonValue], session.to_dict())
    snapshot['revision'] = -1
    with pytest.raises(TypeError, match='non-negative'):
        type(session).from_dict(snapshot)
