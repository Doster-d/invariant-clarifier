"""SQLite storage for immutable managed artifact revisions."""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Unpack

from reqstool_python_decorators.decorators.decorators import Requirements
from sqlalchemy import func, select
from sqlalchemy.engine import Connection

from invariant_clarification.domain.errors import (
    PersistenceConflictError,
    StoredStateError,
    fail,
)
from invariant_clarification.domain.frozen import mutable_json
from invariant_clarification.domain.validation import (
    json_object,
    required_revision,
    required_string,
)
from invariant_clarification.persistence._artifact_records import (
    ARTIFACT_KINDS,
    ArtifactRecord,
    RevisionWrite,
    artifact_content,
    records_from_revision,
)
from invariant_clarification.persistence.schema import (
    MANAGED_REVISIONS,
    SQLiteDatabase,
)

_INVALID_STORED_REVISION = 'invalid stored managed artifact revision'


class SQLiteArtifactRepository:
    """Record artifact revisions in SQLite without editing project files."""

    def __init__(self, path: str | Path | SQLiteDatabase) -> None:
        """Bind a standalone or shared database without opening it."""
        self._database = (
            path
            if isinstance(path, SQLiteDatabase)
            else SQLiteDatabase(path, MANAGED_REVISIONS)
        )

    @property
    def database_path(self) -> Path:
        """Return the bound SQLite path."""
        return self._database.path

    def apply_revision(  # noqa: PLR0913, WPS211
        self,
        *,
        project_id: str,
        session_id: str,
        revision: int,
        expected_revision: int,
        source_verification_set_revision: int,
        artifacts: Mapping[str, Mapping[str, object]],
    ) -> tuple[ArtifactRecord, ...]:
        """Return nonempty stored records, writing or replaying the current revision.

        A new revision must advance from ``expected_revision``. Historical writes,
        changed content at the current revision, and an unexpected current revision
        raise ``PersistenceConflictError``.
        """
        requested = records_from_revision(
            project_id=project_id,
            session_id=session_id,
            revision=revision,
            source_verification_set_revision=source_verification_set_revision,
            artifacts=artifacts,
        )
        return self.apply_prepared_revision(
            requested, expected_revision=expected_revision
        )

    def apply_prepared_revision(
        self,
        requested: tuple[ArtifactRecord, ...],
        *,
        expected_revision: int,
    ) -> tuple[ArtifactRecord, ...]:
        """Store or replay the records already validated for a workspace commit."""
        with self._database.engine.begin() as connection:
            # Lock before reading so competing writes cannot pass the same check.
            connection.exec_driver_sql('BEGIN IMMEDIATE')
            return _apply_records(connection, requested, expected_revision)

    @Requirements('invariant-clarification:CORE_APP_0003')
    def apply_in_transaction(
        self,
        connection: Connection,
        **fields: Unpack[RevisionWrite],
    ) -> tuple[ArtifactRecord, ...]:
        """Return nonempty records using the caller's SQLite write transaction."""
        requested = records_from_revision(**fields)
        return _apply_records(connection, requested, fields['expected_revision'])

    @Requirements('invariant-clarification:CORE_APP_0003')
    def load_latest(
        self,
        *,
        project_id: str,
        session_id: str,
    ) -> tuple[ArtifactRecord, ...]:
        """Load and validate the latest records, or raise ``KeyError`` if absent."""
        with self._database.engine.connect() as connection:
            latest = _latest_revision(connection, project_id, session_id)
            if latest == 0:
                fail(KeyError, 'unknown managed artifact revision')
            records = _read_revision(
                connection,
                project_id=project_id,
                session_id=session_id,
                revision=latest,
            )
        if not records:
            fail(KeyError, 'unknown managed artifact revision')
        return records


def assert_new_revision(
    *, current_revision: int, expected_revision: int, revision: int
) -> None:
    """Admit an advancing revision only from the caller's expected baseline."""
    if current_revision != expected_revision:
        fail(
            PersistenceConflictError,
            'expected artifact revision does not match current revision',
        )
    if revision <= expected_revision:
        fail(PersistenceConflictError, 'stale artifact revision')


def _apply_records(
    connection: Connection,
    requested: tuple[ArtifactRecord, ...],
    expected_revision: int,
) -> tuple[ArtifactRecord, ...]:
    first = requested[0]
    latest = _latest_revision(connection, first.project_id, first.session_id)
    if first.revision == latest:
        existing = _read_revision(
            connection,
            project_id=first.project_id,
            session_id=first.session_id,
            revision=latest,
        )
        if len(existing) != len(requested) or any(
            _canonical_json(artifact_content(stored))
            != _canonical_json(artifact_content(candidate))
            for stored, candidate in zip(existing, requested, strict=True)
        ):
            fail(PersistenceConflictError, 'conflicting artifact revision')
        return existing
    assert_new_revision(
        current_revision=latest,
        expected_revision=expected_revision,
        revision=first.revision,
    )
    connection.execute(
        MANAGED_REVISIONS.insert(),
        [_artifact_row(record) for record in requested],
    )
    return requested


def _latest_revision(connection: Connection, project_id: str, session_id: str) -> int:
    columns = MANAGED_REVISIONS.c
    latest = connection.scalar(
        select(func.max(columns.revision)).where(
            columns.project_id == project_id,
            columns.session_id == session_id,
        ),
    )
    if latest is None:
        return 0
    try:
        return required_revision(latest)
    except ValueError as error:
        raise StoredStateError(_INVALID_STORED_REVISION) from error


def _read_revision(
    connection: Connection,
    *,
    project_id: str,
    session_id: str,
    revision: int,
) -> tuple[ArtifactRecord, ...]:
    columns = MANAGED_REVISIONS.c
    rows = connection.execute(
        select(
            columns.artifact_id,
            columns.kind,
            columns.source_verification_set_revision,
            columns.status,
            columns.payload,
        )
        .where(
            columns.project_id == project_id,
            columns.session_id == session_id,
            columns.revision == revision,
        )
        .order_by(columns.kind, columns.artifact_id),
    )
    try:
        records = tuple(
            ArtifactRecord(
                artifact_id=required_string(row.artifact_id, 'artifact identifier'),
                kind=row.kind,
                project_id=project_id,
                session_id=session_id,
                revision=revision,
                source_verification_set_revision=required_revision(
                    row.source_verification_set_revision,
                ),
                status=required_string(row.status, 'artifact status'),
                payload=json_object(json.loads(row.payload)),
            )
            for row in rows
        )
    except (RecursionError, TypeError, ValueError) as error:
        raise StoredStateError(_INVALID_STORED_REVISION) from error
    if len({record.source_verification_set_revision for record in records}) > 1:
        fail(StoredStateError, 'artifact revision binding mismatch')
    kinds = {record.kind for record in records}
    if len(kinds) != len(records):
        fail(StoredStateError, 'duplicate stored artifact kind')
    if any(kind not in ARTIFACT_KINDS for kind in kinds):
        fail(StoredStateError, 'unsupported stored artifact kind')
    return records


def _artifact_row(record: ArtifactRecord) -> dict[str, object]:
    return {
        'project_id': record.project_id,
        'session_id': record.session_id,
        'revision': record.revision,
        'artifact_id': record.artifact_id,
        'kind': record.kind,
        'source_verification_set_revision': record.source_verification_set_revision,
        'status': record.status,
        'payload': _canonical_json(mutable_json(record.payload)),
    }


def _canonical_json(payload: object) -> str:
    return json.dumps(payload, sort_keys=True, separators=(',', ':'))
