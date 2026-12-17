"""Exercise JSON boundaries with property-based examples."""

from hypothesis import given, settings
from hypothesis import strategies as st
from reqstool_python_decorators.decorators.decorators import SVCs

from invariant_clarification.domain.observation import Observation

_MAX_TEXT_LENGTH = 12
_MAX_CONTAINER_SIZE = 4
_MAX_LEAVES = 16
_MAX_EXAMPLES = 50
_json_scalars = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(),
    st.text(max_size=_MAX_TEXT_LENGTH),
)
_json_values = st.recursive(
    _json_scalars,
    lambda children: st.one_of(
        st.lists(children, max_size=_MAX_CONTAINER_SIZE),
        st.dictionaries(
            st.text(min_size=1, max_size=8),
            children,
            max_size=_MAX_CONTAINER_SIZE,
        ),
    ),
    max_leaves=_MAX_LEAVES,
)
_json_objects = st.dictionaries(
    st.text(min_size=1, max_size=8),
    _json_values,
    max_size=_MAX_CONTAINER_SIZE,
)


@SVCs('invariant-clarification:SVC_CORE_0001')
@settings(max_examples=_MAX_EXAMPLES)
@given(_json_objects)
def test_observation_round_trip_preserves_json(case: dict[str, object]) -> None:
    """Preserve every generated JSON object through normalization and copying."""
    assert Observation.from_value(case).to_dict() == case


@SVCs('invariant-clarification:SVC_CORE_0001')
@settings(max_examples=_MAX_EXAMPLES)
@given(_json_objects)
def test_observation_copy_is_independent(case: dict[str, object]) -> None:
    """Return a fresh mutable copy for each serialization boundary."""
    observation = Observation.from_value(case)
    first = observation.to_dict()
    second = observation.to_dict()

    assert first == second
    assert first is not second
