"""Managed, immutable project artifact revisions."""

# flake8: noqa: WPS210, WPS211, WPS213, WPS214, WPS221, WPS231, WPS527, WPS602
from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable

from invariant_clarification.domain.errors import PersistenceConflictError, fail

_ALLOWED_KINDS = (
    'requirement',
    'verification',
    'change',
    'decision',
    'authorization',
)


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

    payload: Mapping[str, object]

    @property
    def revision_id(self) -> str:
        """Return the stable identifier for this artifact revision."""
        return f'{self.artifact_id}:{self.revision}'


ArtifactRevision = ArtifactRecord


@runtime_checkable
class ArtifactRepository(Protocol):
    """Store managed project artifact revisions behind an adapter."""

    def apply_revision(  # noqa: PLR0913
        self,
        *,
        project_id: str,
        session_id: str,
        revision: int,
        expected_revision: int,
        source_verification_set_revision: int,
        artifacts: Mapping[str, Mapping[str, object]],
    ) -> tuple[ArtifactRecord, ...]:
        """Apply one immutable artifact revision or raise a conflict."""

    def load_latest(
        self,
        *,
        project_id: str,
        session_id: str,
    ) -> tuple[ArtifactRecord, ...]:
        """Load the latest managed artifact revision for a session."""


class SQLiteArtifactRepository:
    """Record artifact revisions in SQLite without editing project files.

    This default adapter records project artifact revisions only. It does not
    mutate OpenSpec files or any other repository files.
    """

    def __init__(self, path: str | Path) -> None:
        """Create a repository backed by ``path``."""
        self._path = str(path)

    def apply_revision(  # noqa: PLR0913
        self,
        *,
        project_id: str,
        session_id: str,
        revision: int,
        expected_revision: int,
        source_verification_set_revision: int,
        artifacts: Mapping[str, Mapping[str, object]],
    ) -> tuple[ArtifactRecord, ...]:
        """Apply one immutable artifact revision atomically."""
        requested = self._records(
            project_id=project_id,
            session_id=session_id,
            revision=revision,
            source_verification_set_revision=source_verification_set_revision,
            artifacts=artifacts,
        )
        with sqlite3.connect(self._path) as connection:
            self._create_schema(connection)
            latest = self._latest_revision(connection, project_id, session_id)
            existing = self._read_revision(
                connection,
                project_id=project_id,
                session_id=session_id,
                revision=revision,
            )
            if existing:
                if self._canonical(existing) != self._canonical(requested):
                    fail(PersistenceConflictError, 'conflicting artifact revision')
                return existing
            if latest != expected_revision:
                fail(
                    PersistenceConflictError,
                    'expected artifact revision does not match current revision',
                )
            if revision <= expected_revision:
                fail(PersistenceConflictError, 'stale artifact revision')
            connection.executemany(
                'INSERT INTO managed_artifact_revisions '
                '(project_id, session_id, revision, artifact_id, kind, '
                'source_verification_set_revision, status, payload) '
                'VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                (
                    (
                        record.project_id,
                        record.session_id,
                        record.revision,
                        record.artifact_id,
                        record.kind,
                        record.source_verification_set_revision,
                        record.status,
                        self._payload_json(record.payload),
                    )
                    for record in requested
                ),
            )
        return requested

    def load_latest(
        self,
        *,
        project_id: str,
        session_id: str,
    ) -> tuple[ArtifactRecord, ...]:
        """Load and validate the latest managed artifact revision."""
        with sqlite3.connect(self._path) as connection:
            self._create_schema(connection)
            latest = self._latest_revision(connection, project_id, session_id)
            if latest == 0:
                fail(KeyError, 'unknown managed artifact revision')
            records = self._read_revision(
                connection,
                project_id=project_id,
                session_id=session_id,
                revision=latest,
            )
        if not records:
            fail(KeyError, 'unknown managed artifact revision')
        source_revisions = {
            record.source_verification_set_revision for record in records
        }
        if len(source_revisions) != 1:
            fail(ValueError, 'artifact revision binding mismatch')
        return records

    @staticmethod
    def _create_schema(connection: sqlite3.Connection) -> None:
        connection.execute(
            'CREATE TABLE IF NOT EXISTS managed_artifact_revisions ('
            'project_id TEXT NOT NULL, '
            'session_id TEXT NOT NULL, '
            'revision INTEGER NOT NULL, '
            'artifact_id TEXT NOT NULL, '
            'kind TEXT NOT NULL, '
            'source_verification_set_revision INTEGER NOT NULL, '
            'status TEXT NOT NULL, '
            'payload TEXT NOT NULL, '
            'PRIMARY KEY (project_id, session_id, revision, artifact_id))',
        )

    @staticmethod
    def _latest_revision(
        connection: sqlite3.Connection,
        project_id: str,
        session_id: str,
    ) -> int:
        row = connection.execute(
            'SELECT MAX(revision) FROM managed_artifact_revisions '
            'WHERE project_id = ? AND session_id = ?',
            (project_id, session_id),
        ).fetchone()
        return 0 if row is None or row[0] is None else int(row[0])

    @classmethod
    def _read_revision(
        cls,
        connection: sqlite3.Connection,
        *,
        project_id: str,
        session_id: str,
        revision: int,
    ) -> tuple[ArtifactRecord, ...]:
        rows = connection.execute(
            'SELECT artifact_id, kind, revision, '
            'source_verification_set_revision, status, payload '
            'FROM managed_artifact_revisions '
            'WHERE project_id = ? AND session_id = ? AND revision = ? '
            'ORDER BY kind, artifact_id',
            (project_id, session_id, revision),
        ).fetchall()
        records: list[ArtifactRecord] = []
        for row in rows:
            payload = json.loads(row[5])
            if not isinstance(payload, dict):
                fail(TypeError, 'artifact payload object required')
            records.append(
                ArtifactRecord(
                    artifact_id=row[0],
                    kind=row[1],
                    project_id=project_id,
                    session_id=session_id,
                    revision=int(row[2]),
                    source_verification_set_revision=int(row[3]),
                    status=row[4],
                    payload=payload,
                ),
            )
        return tuple(records)

    @classmethod
    def _records(  # noqa: C901
        cls,
        *,
        project_id: str,
        session_id: str,
        revision: int,
        source_verification_set_revision: int,
        artifacts: Mapping[str, Mapping[str, object]],
    ) -> tuple[ArtifactRecord, ...]:
        if not project_id or not session_id:
            fail(ValueError, 'project and session identifiers required')
        if revision < 1 or source_verification_set_revision < 1:
            fail(ValueError, 'positive artifact revisions required')
        if not artifacts:
            fail(ValueError, 'artifact records required')
        records: list[ArtifactRecord] = []
        seen_ids: set[str] = set()
        for kind, source in artifacts.items():
            if kind not in _ALLOWED_KINDS:
                fail(ValueError, 'unsupported artifact kind')
            if not isinstance(source, Mapping):
                fail(TypeError, 'artifact record mapping required')
            artifact_id = source.get('artifact_id')
            status = source.get('status')
            payload = source.get('payload')
            if not isinstance(artifact_id, str) or not artifact_id:
                fail(ValueError, 'artifact identifier required')
            if artifact_id in seen_ids:
                fail(ValueError, 'artifact identifiers must be unique')
            if not isinstance(status, str) or not status:
                fail(ValueError, 'artifact status required')
            if not isinstance(payload, Mapping):
                fail(TypeError, 'artifact payload mapping required')
            seen_ids.add(artifact_id)
            cls._payload_json(payload)
            records.append(
                ArtifactRecord(
                    artifact_id=artifact_id,
                    kind=kind,
                    project_id=project_id,
                    session_id=session_id,
                    revision=revision,
                    source_verification_set_revision=source_verification_set_revision,
                    status=status,
                    payload=dict(payload),
                ),
            )
        return tuple(
            sorted(
                records,
                key=lambda record: (record.kind, record.artifact_id),
            ),
        )

    @staticmethod
    def _payload_json(payload: Mapping[str, object]) -> str:
        try:
            return json.dumps(payload, sort_keys=True, separators=(',', ':'))
        except (TypeError, ValueError) as error:
            fail(TypeError, f'JSON artifact payload required: {error}')

    @staticmethod
    def _canonical(records: Sequence[ArtifactRecord]) -> tuple[str, ...]:
        return tuple(
            json.dumps(
                {
                    'artifact_id': record.artifact_id,
                    'kind': record.kind,
                    'project_id': record.project_id,
                    'session_id': record.session_id,
                    'revision': record.revision,
                    'source_verification_set_revision': (
                        record.source_verification_set_revision
                    ),
                    'status': record.status,
                    'payload': record.payload,
                },
                sort_keys=True,
                separators=(',', ':'),
            )
            for record in records
        )
