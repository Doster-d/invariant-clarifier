"""Observation model for deterministic evaluation."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import cast

from invariant_clarification.domain.frozen import mutable_json
from invariant_clarification.domain.types import JsonObject
from invariant_clarification.domain.validation import json_object


@dataclass(frozen=True, slots=True)
class Observation:
    """Represent one JSON-compatible input, output, or exception observation.

    Args:
        value: JSON object containing the observed data.
    """

    value: JsonObject  # noqa: WPS110

    def __post_init__(self) -> None:
        """Validate and normalize the observation value."""
        object.__setattr__(self, 'value', json_object(self.value, 'observation'))

    @classmethod
    def from_value(cls, source: Mapping[str, object]) -> Observation:
        """Validate and wrap a JSON-compatible observation.

        Args:
            source: Mapping containing the observed JSON data.

        Returns:
            An immutable observation.

        Raises:
            InvalidObservationError: If a nested value is not JSON-compatible.
            TypeError: If the source is not a JSON object.
        """
        return cls(value=cast(JsonObject, source))

    def to_dict(self) -> JsonObject:
        """Return an independent, recursively mutable copy of the observation."""
        return cast(JsonObject, mutable_json(self.value))

    @classmethod
    def from_dict(cls, source: Mapping[str, object]) -> Observation:
        """Restore an observation from a serialized mapping.

        Args:
            source: Mapping containing the serialized observation.

        Returns:
            An immutable observation.

        Raises:
            InvalidObservationError: If a nested value is not JSON-compatible.
            TypeError: If the source is not a JSON object.
        """
        return cls.from_value(source)
