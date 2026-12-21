"""Query, validate, and store revisioned SQLite session snapshots."""

import json
from typing import Literal, cast

from sqlalchemy import Connection, Integer, Nullable, Select, Table, Text, and_, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.sql import type_coerce

from invariant_clarification.domain.errors import (
    PersistenceConflictError,
    StoredStateError,
    fail,
)
from invariant_clarification.domain.types import JsonObject
from invariant_clarification.persistence.schema import (
    ARTIFACT_SNAPSHOTS,
    SESSION_REVISIONS,
)
from invariant_clarification.session import ClarificationSession

_INVALID_SESSION = 'invalid stored session snapshot'
_DECODE_ERRORS = (KeyError, RecursionError, TypeError, ValueError)


def latest_snapshot(table: Table, session_id: str) -> Select[tuple[int, str]]:
    """Select the latest row identity and snapshot in one table."""
    return (
        select(
            type_coerce(table.c.revision, Integer).label('revision'),
            type_coerce(table.c.snapshot, Text).label('snapshot'),
        )
        .where(table.c.session_id == session_id)
        .order_by(table.c.revision.desc())
        .limit(1)
    )


def project_snapshot(
    session_id: str,
) -> Select[tuple[int, str, int | None, str | None]]:
    """Select the latest session and the newest artifacts not ahead of it."""
    latest = latest_snapshot(SESSION_REVISIONS, session_id).subquery()
    artifacts = ARTIFACT_SNAPSHOTS.c
    artifact_revision = (
        select(artifacts.revision)
        .where(
            artifacts.session_id == session_id,
            artifacts.revision <= latest.c.revision,
        )
        .order_by(artifacts.revision.desc())
        .limit(1)
        .correlate(latest)
        .scalar_subquery()
    )
    return select(
        type_coerce(latest.c.revision, Integer).label('revision'),
        type_coerce(latest.c.snapshot, Text).label('snapshot'),
        Nullable(type_coerce(artifacts.revision, Integer).label('artifact_revision')),
        Nullable(type_coerce(artifacts.snapshot, Text).label('artifact_snapshot')),
    ).join_from(
        latest,
        ARTIFACT_SNAPSHOTS,
        and_(
            artifacts.session_id == session_id,
            artifacts.revision == artifact_revision,
        ),
        isouter=True,
    )


def _decode_object(snapshot: str, message: str) -> dict[str, object]:
    try:
        decoded = json.loads(snapshot)
    except _DECODE_ERRORS as error:
        raise StoredStateError(message) from error
    if not isinstance(decoded, dict):
        fail(StoredStateError, message)
    return decoded


def decode_session(
    snapshot: str, session_id: str, revision: int
) -> ClarificationSession:
    """Decode a session and check its identity against the stored row."""
    payload = _decode_object(snapshot, _INVALID_SESSION)
    try:
        session = ClarificationSession.from_dict(cast(JsonObject, payload))
    except _DECODE_ERRORS as error:
        raise StoredStateError(_INVALID_SESSION) from error
    if session.session_id != session_id or session.revision != revision:
        fail(StoredStateError, _INVALID_SESSION)
    return session


def decode_artifacts(snapshot: str, revision: int) -> dict[str, object]:
    """Decode artifact state with the revision from its stored row."""
    artifacts = _decode_object(snapshot, 'invalid stored artifact snapshot')
    artifacts['revision'] = revision
    return artifacts


def matches_session_snapshot(
    stored: str,
    snapshot: str,
    *,
    mode: Literal['session-revision', 'bound-intent', 'exact'],
) -> bool:
    """Match exact bytes or, where allowed, two omitted empty history fields."""
    if stored == snapshot:
        return True
    if mode == 'exact':
        return False
    try:
        legacy = _decode_object(stored, _INVALID_SESSION)
    except StoredStateError:
        # A malformed journal snapshot is still a conflicting intent.
        if mode == 'bound-intent':
            return False
        raise
    if 'evaluated_observations' in legacy and 'source_references' in legacy:
        return False
    legacy.setdefault('evaluated_observations', [])
    legacy.setdefault('source_references', [])
    return json.dumps(legacy, sort_keys=True) == snapshot


def save_revision(
    connection: Connection,
    table: Table,
    session_id: str,
    revision: int,
    snapshot: str,
) -> None:
    """Insert a revision or verify that the stored snapshot matches it."""
    connection.execute(
        insert(table)
        .values(session_id=session_id, revision=revision, snapshot=snapshot)
        .on_conflict_do_nothing(index_elements=[table.c.session_id, table.c.revision]),
    )
    stored = connection.scalar(
        select(table.c.snapshot).where(
            table.c.session_id == session_id,
            table.c.revision == revision,
        ),
    )
    mode = 'session-revision' if table is SESSION_REVISIONS else 'exact'
    if stored is None or not matches_session_snapshot(stored, snapshot, mode=mode):
        fail(PersistenceConflictError, f'conflicting revision in {table.name}')
