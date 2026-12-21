"""Property and oracle candidate models."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import cast

from invariant_clarification.domain._traceability import (
    DESCRIPTION,
    REQUIRED_DATA,
    REVISION,
    SCOPE,
)
from invariant_clarification.domain.enums import CandidateStatus, PropertyStatus
from invariant_clarification.domain.errors import fail
from invariant_clarification.domain.types import JsonObject, JsonValue
from invariant_clarification.domain.validation import (
    required_revision,
    required_string,
    string_tuple,
)

_PROPERTY_ID = 'property_id'
_STATUS = 'status'
_CANDIDATE_ID = 'candidate_id'
_INTERPRETATION = 'interpretation'
_APPLICABILITY = 'applicability_expression'
_SUFFICIENCY = 'sufficiency_expression'
_PREDICATE = 'predicate_expression'


def _validate_property(model: Property) -> None:  # noqa: WPS213
    required_string(model.property_id, _PROPERTY_ID)
    required_revision(model.revision)
    required_string(model.description, DESCRIPTION)
    required_string(model.scope, SCOPE)
    if not isinstance(model.status, PropertyStatus):
        fail(TypeError, 'property status required')
    object.__setattr__(
        model,
        REQUIRED_DATA,
        string_tuple(model.required_data, REQUIRED_DATA),
    )


def _validate_candidate(model: OracleCandidate) -> None:  # noqa: WPS213
    required_string(model.candidate_id, _CANDIDATE_ID)
    required_string(model.interpretation, _INTERPRETATION)
    if model.property_id is not None:
        required_string(model.property_id, _PROPERTY_ID)
    required_revision(model.property_revision)
    required_string(model.scope, SCOPE)
    object.__setattr__(
        model,
        REQUIRED_DATA,
        string_tuple(model.required_data, REQUIRED_DATA),
    )
    required_string(model.applicability_expression, _APPLICABILITY)
    required_string(model.sufficiency_expression, _SUFFICIENCY)
    required_string(model.predicate_expression, _PREDICATE)
    if not isinstance(model.status, CandidateStatus):
        fail(TypeError, 'candidate status required')


@dataclass(frozen=True, slots=True)
class Property:
    """Describe a versioned property under clarification.

    Args:
        property_id: Stable identifier for the disputed property.
        revision: Positive revision number for this property.
        description: Human-readable property description.
        scope: Scope in which the property applies.
        required_data: Names of data fields required to evaluate the property.
        status: Whether the property is open or approved.
    """

    property_id: str
    revision: int
    description: str
    scope: str
    required_data: tuple[str, ...]
    status: PropertyStatus = PropertyStatus.OPEN

    def __post_init__(self) -> None:
        """Validate status and freeze the required-data names."""
        _validate_property(self)

    def to_dict(self) -> JsonObject:
        """Return the property as a JSON-compatible dictionary."""
        return {
            _PROPERTY_ID: self.property_id,
            REVISION: self.revision,
            DESCRIPTION: self.description,
            SCOPE: self.scope,
            REQUIRED_DATA: list(self.required_data),
            _STATUS: self.status.value,
        }

    @classmethod
    def from_dict(cls, source: Mapping[str, object]) -> Property:
        """Restore a property, using ``OPEN`` when its status is omitted."""
        status = source.get(_STATUS, PropertyStatus.OPEN.value)
        if not isinstance(status, str):
            fail(TypeError, 'property status string required')
        return cls(
            property_id=cast(str, source.get(_PROPERTY_ID)),
            revision=cast(int, source.get(REVISION)),
            description=cast(str, source.get(DESCRIPTION)),
            scope=cast(str, source.get(SCOPE)),
            required_data=cast(tuple[str, ...], source.get(REQUIRED_DATA)),
            status=PropertyStatus(status),
        )


@dataclass(frozen=True, slots=True)
class OracleCandidate:
    """Represent one interpretation of a property using CEL expressions.

    Args:
        candidate_id: Stable identifier for the candidate.
        interpretation: Human-readable interpretation of the property.
        property_revision: Revision of the property being interpreted.
        scope: Scope in which the candidate applies.
        required_data: Names of data fields required by the expressions.
        applicability_expression: CEL expression that returns applicability.
        sufficiency_expression: CEL expression that returns data sufficiency.
        predicate_expression: CEL expression that returns the property result.
        status: Candidate lifecycle status.
        property_id: Owning property, assigned when a local candidate joins a session.
    """

    candidate_id: str
    interpretation: str
    property_revision: int
    scope: str
    required_data: tuple[str, ...]
    applicability_expression: str
    sufficiency_expression: str
    predicate_expression: str
    status: CandidateStatus = CandidateStatus.ACTIVE
    property_id: str | None = None

    def __post_init__(self) -> None:
        """Reject missing CEL expressions before storing candidate data."""
        _validate_candidate(self)

    def with_status(self, status: CandidateStatus) -> OracleCandidate:
        """Return a copy with the requested lifecycle status."""
        return replace(self, status=status)

    def to_dict(self, *, enclosing_property: Property | None = None) -> JsonObject:
        """Serialize ownership unless the enclosing record already identifies it."""
        payload: dict[str, JsonValue] = {
            _CANDIDATE_ID: self.candidate_id,
            _INTERPRETATION: self.interpretation,
            'property_revision': self.property_revision,
            SCOPE: self.scope,
            REQUIRED_DATA: list(self.required_data),
            _APPLICABILITY: self.applicability_expression,
            _SUFFICIENCY: self.sufficiency_expression,
            _PREDICATE: self.predicate_expression,
            _STATUS: self.status.value,
        }
        property_id = self.property_id
        if property_id is not None and (
            enclosing_property is None or property_id != enclosing_property.property_id
        ):
            payload[_PROPERTY_ID] = property_id
        return payload

    @classmethod
    def from_dict(cls, source: Mapping[str, object]) -> OracleCandidate:
        """Restore a candidate with an explicit status and three CEL expressions."""
        status = source.get(_STATUS)
        if not isinstance(status, str):
            fail(TypeError, 'status string required')
        return cls(
            candidate_id=cast(str, source.get(_CANDIDATE_ID)),
            interpretation=cast(str, source.get(_INTERPRETATION)),
            property_id=required_string(source[_PROPERTY_ID], _PROPERTY_ID)
            if _PROPERTY_ID in source
            else None,
            property_revision=cast(int, source.get('property_revision')),
            scope=cast(str, source.get(SCOPE)),
            required_data=cast(tuple[str, ...], source.get(REQUIRED_DATA)),
            applicability_expression=cast(str, source.get(_APPLICABILITY)),
            sufficiency_expression=cast(str, source.get(_SUFFICIENCY)),
            predicate_expression=cast(str, source.get(_PREDICATE)),
            status=CandidateStatus(status),
        )
