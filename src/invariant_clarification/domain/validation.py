"""Validation helpers for typed clarification models."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import cast

from invariant_clarification.domain.errors import InvalidObservationError, fail
from invariant_clarification.domain.frozen import (
    FrozenDict,
    FrozenList,
    frozen_mapping,
    frozen_sequence,
)
from invariant_clarification.domain.types import JsonValue, is_json_array

type _JsonContainer = Mapping[object, object] | Sequence[object]
type _FrozenContainer = FrozenDict | FrozenList


class _JsonNormalizer:
    def __init__(self) -> None:
        # Hold each source alive so ephemeral containers cannot reuse an ID.
        self._containers: dict[int, tuple[_JsonContainer, _FrozenContainer | None]] = {}

    def sequence(self, entries: Sequence[object]) -> FrozenList:
        return frozen_sequence(self.normalize(entry) for entry in entries)

    def mapping(self, entries: Mapping[object, object]) -> FrozenDict:
        normalized: dict[str, JsonValue] = {}
        for key, entry in entries.items():
            if not isinstance(key, str):
                fail(InvalidObservationError, 'JSON-compatible')
            normalized[key] = self.normalize(entry)
        return frozen_mapping(normalized)

    def normalize(self, candidate: object) -> JsonValue:
        if candidate is None or isinstance(candidate, (bool, int, str)):
            return candidate
        if isinstance(candidate, float):
            if not math.isfinite(candidate):
                fail(InvalidObservationError, 'JSON-compatible')
            return candidate
        if isinstance(candidate, Mapping) or is_json_array(candidate):
            return self._container(candidate)
        return fail(InvalidObservationError, 'JSON-compatible')

    def _container(self, candidate: _JsonContainer) -> _FrozenContainer:
        identity = id(candidate)
        known = self._containers.get(identity)
        if known is not None:
            normalized = known[1]
            if normalized is None:
                fail(InvalidObservationError, 'cyclic value is not JSON-compatible')
            return normalized

        # An unfinished entry is on the current path; a finished one can be reused.
        self._containers[identity] = candidate, None
        normalized = (
            self.mapping(candidate)
            if isinstance(candidate, Mapping)
            else self.sequence(candidate)
        )
        self._containers[identity] = candidate, normalized
        return normalized


def json_value(candidate: object) -> JsonValue:
    """Reject cycles, non-finite numbers, byte sequences and non-JSON objects."""
    try:
        return _JsonNormalizer().normalize(candidate)
    except RecursionError:
        return fail(InvalidObservationError, 'JSON-compatible nesting is too deep')


def json_object(candidate: object) -> FrozenDict:
    """Require an object at the root, even if a scalar is valid JSON."""
    normalized = json_value(candidate)
    if not isinstance(normalized, FrozenDict):
        fail(TypeError, 'object required')
    return normalized


def string_tuple(
    candidate: object,
    name: str,
    *,
    allow_empty: bool = False,
) -> tuple[str, ...]:
    """Keep ordered IDs intact; never interpret strings or mapping keys as lists."""
    if not is_json_array(candidate):
        fail(TypeError, f'{name} string sequence required')
    entries = tuple(candidate)
    if (not allow_empty and not entries) or not all(
        isinstance(entry, str) and entry for entry in entries
    ):
        fail(ValueError, f'{name} non-empty strings required')
    return cast(tuple[str, ...], entries)


def required_string(candidate: object, name: str) -> str:
    """Preserve whitespace and reject empty or non-string fields without coercion."""
    if not isinstance(candidate, str) or not candidate:
        fail(ValueError, f'{name} non-empty string required')
    return candidate


def required_revision(candidate: object) -> int:
    """Accept positive integers only, excluding Python's boolean integer subtype."""
    if not isinstance(candidate, int) or isinstance(candidate, bool) or candidate < 1:
        fail(ValueError, 'positive revision required')
    return candidate
