"""Property and oracle candidate models."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace

from invariant_clarification.domain.enums import CandidateStatus, PropertyStatus
from invariant_clarification.domain.errors import fail
from invariant_clarification.domain.field_names import candidate_names, property_names
from invariant_clarification.domain.types import JsonObject
from invariant_clarification.domain.validation import (
    required_revision,
    required_string,
    string_tuple,
)


def _validate_property(model: Property) -> None:  # noqa: WPS213
    required_string(model.property_id, property_names[0])
    required_revision(model.revision)
    required_string(model.description, property_names[2])
    required_string(model.scope, property_names[3])
    if not isinstance(model.status, PropertyStatus):
        fail(TypeError, 'property status required')
    object.__setattr__(
        model,
        property_names[4],
        string_tuple(model.required_data, property_names[4]),
    )


def _validate_candidate(model: OracleCandidate) -> None:  # noqa: WPS213
    required_string(model.candidate_id, candidate_names[0])
    required_string(model.interpretation, candidate_names[1])
    required_revision(model.property_revision)
    required_string(model.scope, candidate_names[3])
    object.__setattr__(
        model,
        candidate_names[4],
        string_tuple(model.required_data, candidate_names[4]),
    )
    required_string(model.applicability_expression, candidate_names[5])
    required_string(model.sufficiency_expression, candidate_names[6])
    required_string(model.predicate_expression, candidate_names[7])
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
        """Validate and normalize the property fields."""
        _validate_property(self)

    def to_dict(self) -> JsonObject:
        """Return the property as a JSON-compatible dictionary."""
        return {
            property_names[0]: self.property_id,
            property_names[1]: self.revision,
            property_names[2]: self.description,
            property_names[3]: self.scope,
            property_names[4]: list(self.required_data),
            property_names[5]: self.status.value,
        }

    @classmethod
    def from_dict(cls, source: Mapping[str, object]) -> Property:
        """Restore a property from a serialized mapping.

        Args:
            source: Mapping containing the property fields.

        Returns:
            A validated property instance.

        Raises:
            TypeError: If a field has an invalid serialized type.
            ValueError: If a required field or enum value is invalid.
        """
        status = source.get(property_names[5], PropertyStatus.OPEN.value)
        if not isinstance(status, str):
            fail(TypeError, 'property status string required')
        return cls(
            property_id=required_string(
                source.get(property_names[0]),
                property_names[0],
            ),
            revision=required_revision(source.get(property_names[1])),
            description=required_string(
                source.get(property_names[2]),
                property_names[2],
            ),
            scope=required_string(source.get(property_names[3]), property_names[3]),
            required_data=string_tuple(
                source.get(property_names[4]),
                property_names[4],
            ),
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

    def __post_init__(self) -> None:
        """Validate and normalize the candidate fields."""
        _validate_candidate(self)

    def with_status(self, status: CandidateStatus) -> OracleCandidate:
        """Return a copy with the requested lifecycle status.

        Args:
            status: Lifecycle status for the returned candidate.

        Returns:
            A candidate with the same fields and the new status.
        """
        return replace(self, status=status)

    def to_dict(self) -> JsonObject:
        """Return the candidate as a JSON-compatible dictionary."""
        return {
            candidate_names[0]: self.candidate_id,
            candidate_names[1]: self.interpretation,
            candidate_names[2]: self.property_revision,
            candidate_names[3]: self.scope,
            candidate_names[4]: list(self.required_data),
            candidate_names[5]: self.applicability_expression,
            candidate_names[6]: self.sufficiency_expression,
            candidate_names[7]: self.predicate_expression,
            candidate_names[8]: self.status.value,
        }

    @classmethod
    def from_dict(cls, source: Mapping[str, object]) -> OracleCandidate:
        """Restore a candidate from a serialized mapping.

        Args:
            source: Mapping containing all candidate fields.

        Returns:
            A validated candidate instance.

        Raises:
            TypeError: If a field has an invalid serialized type.
            ValueError: If a required field or enum value is invalid.
        """
        status = source.get(candidate_names[8])
        if not isinstance(status, str):
            fail(TypeError, 'status string required')
        return cls(
            candidate_id=required_string(
                source.get(candidate_names[0]),
                candidate_names[0],
            ),
            interpretation=required_string(
                source.get(candidate_names[1]),
                candidate_names[1],
            ),
            property_revision=required_revision(
                source.get(candidate_names[2]),
            ),
            scope=required_string(
                source.get(candidate_names[3]),
                candidate_names[3],
            ),
            required_data=string_tuple(
                source.get(candidate_names[4]),
                candidate_names[4],
            ),
            applicability_expression=required_string(
                source.get(candidate_names[5]),
                candidate_names[5],
            ),
            sufficiency_expression=required_string(
                source.get(candidate_names[6]),
                candidate_names[6],
            ),
            predicate_expression=required_string(
                source.get(candidate_names[7]),
                candidate_names[7],
            ),
            status=CandidateStatus(status),
        )
