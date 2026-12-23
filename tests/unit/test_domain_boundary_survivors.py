"""Exercise edge cases at the public domain model boundaries."""

import sys
from collections.abc import Iterator, Mapping

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.unit.fixtures import make_property

from invariant_clarification.domain.candidates import Property
from invariant_clarification.domain.errors import InvalidObservationError
from invariant_clarification.domain.observation import Observation

_INVALID_REVISIONS = (True, 1.5, '1')
_SHARED_DEPTH = 5
_LEAF_READ_BUDGET = 4


class _ReadCountingMapping(Mapping[str, object]):
    """Track value reads against a source mapping."""

    def __init__(self, entries: Mapping[str, object]) -> None:
        self._entries = entries
        self.reads = 0

    def __getitem__(self, key: str) -> object:
        """Read a source value and count the access."""
        self.reads += 1
        return self._entries[key]

    def __iter__(self) -> Iterator[str]:
        """Iterate over the source keys."""
        return iter(self._entries)

    def __len__(self) -> int:
        """Return the number of source entries."""
        return len(self._entries)


@pytest.mark.parametrize('required_data', [[], [''], [1]])
def test_property_rejects_bad_required_data(required_data: object) -> None:
    """Reject an empty list, empty field name, and non-string field name."""
    payload = {**make_property().to_dict(), 'required_data': required_data}

    with pytest.raises(ValueError, match='required_data'):
        Property.from_dict(payload)


@pytest.mark.parametrize('revision', _INVALID_REVISIONS)
@SVCs('invariant-clarification:SVC_CORE_0005')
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


def test_shared_mapping_bounds_reads() -> None:
    """Preserve every branch without rereading the leaf for every path."""
    expected: Mapping[str, object] = {'status': 'ready'}
    leaf = _ReadCountingMapping(expected)
    source: Mapping[str, object] = leaf
    for _ in range(_SHARED_DEPTH):
        source = {'left': source, 'right': source}
        expected = {'left': expected, 'right': expected}

    assert Observation.from_value(source).to_dict() == expected
    # Allow multiple passes over the leaf, but not one read for each of 32 paths.
    assert leaf.reads <= _LEAF_READ_BUDGET
