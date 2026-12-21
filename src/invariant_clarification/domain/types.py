"""Shared JSON type aliases for the clarification core."""

from collections.abc import Mapping, Sequence
from typing import TypeGuard

type JsonPrimitive = bool | int | float | str | None
type JsonValue = JsonPrimitive | Sequence[JsonValue] | Mapping[str, JsonValue]
type JsonObject = Mapping[str, JsonValue]


def is_json_array(candidate: object) -> TypeGuard[Sequence[object]]:
    """Recognize ordered JSON containers without treating text or bytes as arrays."""
    return isinstance(candidate, Sequence) and not isinstance(
        candidate, (str, bytes, bytearray, memoryview)
    )
