"""Managed artifact records and their shared JSON representation."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TypedDict, Unpack

from invariant_clarification.domain.errors import InvalidObservationError, fail
from invariant_clarification.domain.frozen import FrozenDict, mutable_json
from invariant_clarification.domain.types import JsonObject
from invariant_clarification.domain.validation import json_object, required_revision

ARTIFACT_KINDS = ('requirement', 'verification', 'change', 'decision', 'authorization')
_PAYLOAD = 'payload'


@dataclass(frozen=True, slots=True)
class ArtifactRecord:
    """One immutable, named project artifact revision."""

    artifact_id: str
    kind: str
    project_id: str
    session_id: str
    revision: int
    source_verification_set_revision: int
    status: str
    payload: JsonObject
    commit_id: str | None = None
    changed_paths: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """Detach input payloads without recopying an already frozen revision."""
        if not isinstance(self.payload, FrozenDict):
            object.__setattr__(self, _PAYLOAD, _freeze_payload(self.payload))

    @property
    def revision_id(self) -> str:
        """Return the stable identifier for this artifact revision."""
        return f'{self.artifact_id}:{self.revision}'


ArtifactRevision = ArtifactRecord


class _RevisionFields(TypedDict):
    """Fields shared by revision writes and record preparation."""

    project_id: str
    session_id: str
    revision: int
    source_verification_set_revision: int
    artifacts: Mapping[str, Mapping[str, object]]


class RevisionWrite(_RevisionFields):
    """Named arguments shared by standalone and transaction-owned writes."""

    expected_revision: int


def _freeze_payload(payload: Mapping[str, object]) -> FrozenDict:
    if isinstance(payload, FrozenDict):
        return payload
    try:
        return json_object(payload)
    except InvalidObservationError:
        fail(TypeError, 'JSON artifact payload required')


def records_from_revision(
    **fields: Unpack[_RevisionFields],
) -> tuple[ArtifactRecord, ...]:
    """Validate named records and order them deterministically."""
    if not fields['project_id'] or not fields['session_id']:
        fail(ValueError, 'project and session identifiers required')
    required_revision(fields['revision'])
    required_revision(fields['source_verification_set_revision'])
    if not fields['artifacts']:
        fail(ValueError, 'artifact records required')
    records = [
        _record_from_source(kind, source, fields)
        for kind, source in fields['artifacts'].items()
    ]
    if len({record.artifact_id for record in records}) != len(records):
        fail(ValueError, 'artifact identifiers must be unique')
    return tuple(sorted(records, key=lambda record: record.kind))


def _record_from_source(
    kind: str,
    source: Mapping[str, object],
    fields: _RevisionFields,
) -> ArtifactRecord:
    if kind not in ARTIFACT_KINDS:
        fail(ValueError, 'unsupported artifact kind')
    if not isinstance(source, Mapping):
        fail(TypeError, 'artifact record mapping required')
    artifact_id = source.get('artifact_id')
    status = source.get('status')
    payload = source.get(_PAYLOAD)
    if not isinstance(artifact_id, str) or not artifact_id:
        fail(ValueError, 'artifact identifier required')
    if not isinstance(status, str) or not status:
        fail(ValueError, 'artifact status required')
    if not isinstance(payload, Mapping):
        fail(TypeError, 'artifact payload mapping required')
    return ArtifactRecord(
        artifact_id=artifact_id,
        kind=kind,
        project_id=fields['project_id'],
        session_id=fields['session_id'],
        revision=fields['revision'],
        source_verification_set_revision=fields['source_verification_set_revision'],
        status=status,
        payload=_freeze_payload(payload),
    )


def artifact_content(record: ArtifactRecord) -> dict[str, object]:
    """Return JSON-ready revision content without the workspace commit metadata."""
    return {
        'artifact_id': record.artifact_id,
        'kind': record.kind,
        'project_id': record.project_id,
        'session_id': record.session_id,
        'revision': record.revision,
        'source_verification_set_revision': record.source_verification_set_revision,
        'status': record.status,
        _PAYLOAD: mutable_json(record.payload),
    }
