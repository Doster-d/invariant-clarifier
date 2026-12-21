"""Common field names and binding rules for verification traceability."""

from typing import Protocol

from invariant_clarification.domain.errors import fail
from invariant_clarification.domain.validation import (
    required_revision,
    required_string,
    string_tuple,
)

DESCRIPTION = 'description'
REQUIRED_DATA = 'required_data'
REQUIREMENT_ID = 'requirement_id'
REVISION = 'revision'
SCOPE = 'scope'
SVC_IDS = 'svc_ids'

type RevisionBinding = tuple[str, int, tuple[str, ...]]


class _RevisionTrace(Protocol):
    @property
    def requirement_id(self) -> str: ...

    @property
    def revision(self) -> int: ...

    @property
    def svc_ids(self) -> tuple[str, ...]: ...


class _EvidenceTrace(_RevisionTrace, Protocol):
    @property
    def scope(self) -> str: ...


def normalize_evidence_binding(record: _EvidenceTrace) -> None:
    """Validate the scope, requirement revision, and linked verification cases."""
    required_string(record.scope, SCOPE)
    requirement_id, svc_ids = required_traceability_ids(
        record.requirement_id,
        record.svc_ids,
    )
    required_revision(record.revision)
    object.__setattr__(record, REQUIREMENT_ID, requirement_id)
    object.__setattr__(record, SVC_IDS, svc_ids)


def revision_binding(record: _RevisionTrace) -> RevisionBinding:
    """Identify a requirement revision and its ordered verification cases."""
    return record.requirement_id, record.revision, record.svc_ids


def artifact_id(candidate: object, name: str) -> str:
    """Reject empty identifiers and whitespace anywhere in an identifier."""
    identifier = required_string(candidate, name)
    if any(character.isspace() for character in identifier):
        fail(ValueError, f'{name} must not contain whitespace')
    return identifier


def validated_svc_ids(
    candidate: object,
    *,
    allow_empty: bool = False,
) -> tuple[str, ...]:
    """Preserve SVC order while rejecting empty or whitespace-containing IDs."""
    services = string_tuple(candidate, SVC_IDS, allow_empty=allow_empty)
    if any(any(character.isspace() for character in svc) for svc in services):
        fail(ValueError, 'svc_ids must not contain whitespace')
    return services


def required_traceability_ids(
    requirement_id: object,
    svc_ids: object,
) -> tuple[str, tuple[str, ...]]:
    """Require both a requirement ID and at least one linked SVC ID."""
    requirement = artifact_id(requirement_id, REQUIREMENT_ID)
    return requirement, validated_svc_ids(svc_ids)
