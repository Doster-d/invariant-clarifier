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
from invariant_clarification.domain.types import JsonObject, JsonValue


def json_list(entries: Sequence[object], path: str) -> FrozenList:
    """Normalize a JSON sequence recursively."""
    return frozen_sequence(
        json_value(entry, f'{path}[{index}]') for index, entry in enumerate(entries)
    )


def json_mapping(entries: Mapping[object, object], path: str) -> FrozenDict:
    """Normalize a JSON mapping recursively."""
    normalized: dict[str, JsonValue] = {}
    for key, entry in entries.items():
        if not isinstance(key, str):
            fail(InvalidObservationError, 'JSON-compatible')
        normalized[key] = json_value(entry, f'{path}.{key}')
    return frozen_mapping(normalized)


def json_value(candidate: object, path: str = '$') -> JsonValue:
    """Normalize one JSON-compatible value."""
    if candidate is None or isinstance(candidate, (bool, int, str)):
        return candidate
    if isinstance(candidate, float):
        if not math.isfinite(candidate):
            fail(InvalidObservationError, 'JSON-compatible')
        return candidate
    if isinstance(candidate, Mapping):
        return json_mapping(cast(Mapping[object, object], candidate), path)
    if isinstance(candidate, Sequence) and not isinstance(
        candidate,
        (str, bytes, bytearray),
    ):
        return json_list(cast(Sequence[object], candidate), path)
    return fail(InvalidObservationError, 'JSON-compatible')


def json_object(candidate: object, name: str) -> JsonObject:
    """Normalize and validate a JSON object."""
    normalized = json_value(candidate, name)
    if not isinstance(normalized, Mapping):
        fail(TypeError, 'object required')
    return normalized


def string_tuple(
    candidate: object,
    name: str,
    *,
    allow_empty: bool = False,
) -> tuple[str, ...]:
    """Validate a string sequence."""
    if not isinstance(candidate, (list, tuple)):
        fail(TypeError, f'{name} string sequence required')
    entries = tuple(cast(tuple[object, ...], tuple(candidate)))
    if (not allow_empty and not entries) or not all(
        isinstance(entry, str) and entry for entry in entries
    ):
        fail(ValueError, f'{name} non-empty strings required')
    return cast(tuple[str, ...], entries)


def required_string(candidate: object, name: str) -> str:
    """Validate a required non-empty string."""
    if not isinstance(candidate, str) or not candidate:
        fail(ValueError, f'{name} non-empty string required')
    return candidate


def required_revision(candidate: object) -> int:
    """Validate a positive revision number."""
    if not isinstance(candidate, int) or isinstance(candidate, bool) or candidate < 1:
        fail(ValueError, 'positive revision required')
    return candidate
