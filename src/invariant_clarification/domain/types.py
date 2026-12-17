"""Shared JSON type aliases for the clarification core."""

from collections.abc import Mapping, Sequence

type JsonPrimitive = bool | int | float | str | None
type JsonValue = JsonPrimitive | Sequence[JsonValue] | Mapping[str, JsonValue]
type JsonObject = Mapping[str, JsonValue]
