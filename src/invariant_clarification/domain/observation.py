"""Observation model for deterministic evaluation."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import cast

from invariant_clarification.domain.frozen import mutable_json
from invariant_clarification.domain.types import JsonObject
from invariant_clarification.domain.validation import json_object

CEL_DYNAMIC_FIELDS = ('input', 'result', 'exception', 'applicable')
CEL_SUFFICIENCY_FIELD = 'sufficient'
SUPPORTED_VARIABLES = frozenset((*CEL_DYNAMIC_FIELDS, CEL_SUFFICIENCY_FIELD))


@dataclass(frozen=True, slots=True)
class Observation:
    """Represent one JSON-compatible input, output, or exception observation.

    Args:
        value: JSON object containing the observed data.
    """

    value: JsonObject  # noqa: WPS110

    def __post_init__(self) -> None:
        """Validate and normalize the observation value."""
        object.__setattr__(self, 'value', json_object(self.value))

    @classmethod
    def from_value(cls, source: Mapping[str, object]) -> Observation:
        """Validate and freeze a JSON-compatible observation.

        Raises:
            InvalidObservationError: If the input contains non-JSON data.
            TypeError: If the input is JSON-compatible but not an object.
        """
        return cls(value=cast(JsonObject, source))

    def to_dict(self) -> JsonObject:
        """Return an independent, recursively mutable copy of the observation."""
        return cast(JsonObject, mutable_json(self.value))

    @classmethod
    def from_dict(cls, source: Mapping[str, object]) -> Observation:
        """Restore serialized data under the same contract as ``from_value``."""
        return cls.from_value(source)
