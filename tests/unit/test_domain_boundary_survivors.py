"""Exercise invalid input at the public domain model boundaries."""

import sys
from collections.abc import Mapping

import pytest
from tests.unit.fixtures import make_property

from invariant_clarification.domain.candidates import Property
from invariant_clarification.domain.errors import InvalidObservationError
from invariant_clarification.domain.observation import Observation

_INVALID_REVISIONS = (True, 1.5, '1')


@pytest.mark.parametrize('required_data', [[], [''], [1]])
def test_property_rejects_bad_required_data(required_data: object) -> None:
    """Reject an empty list, empty field name, and non-string field name."""
    payload = {**make_property().to_dict(), 'required_data': required_data}

    with pytest.raises(ValueError, match='required_data'):
        Property.from_dict(payload)


@pytest.mark.parametrize('revision', _INVALID_REVISIONS)
def test_property_rejects_non_integer_revisions(revision: object) -> None:
    """Reject boolean, fractional, and string revisions without coercion."""
    payload = {**make_property().to_dict(), 'revision': revision}

    with pytest.raises(ValueError, match='revision'):
        Property.from_dict(payload)


def test_observation_handles_deep_json() -> None:
    """Keep the structure or reject it with the public observation exception."""
    observation: dict[str, object] = {}
    depth = sys.getrecursionlimit()
    for _ in range(depth):
        observation = {'child': observation}

    try:
        restored = Observation.from_value(observation)
    except InvalidObservationError:
        return

    node: object = restored.value
    for _ in range(depth):
        assert isinstance(node, Mapping)
        assert tuple(node) == ('child',)
        node = node['child']
    assert node == {}
