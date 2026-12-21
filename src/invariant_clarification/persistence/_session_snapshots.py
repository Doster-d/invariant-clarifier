"""Query, validate, and store revisioned SQLite session snapshots."""

from typing import cast

from sqlalchemy import Connection, Integer, Nullable, Select, Table, Text, and_, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.sql import type_coerce

from invariant_clarification.domain.errors import (
    PersistenceConflictError,
    StoredStateError,
    fail,
)
from invariant_clarification.domain.types import JsonObject
from invariant_clarification.persistence import _snapshot_payloads
from invariant_clarification.persistence.schema import (
    ARTIFACT_SNAPSHOTS,
    SESSION_REVISIONS,
)
from invariant_clarification.session import ClarificationSession


def latest_snapshot(table: Table, session_id: str) -> Select[tuple[int, str]]:
    """Select the latest row identity and snapshot in one table."""
    return (
        _snapshots_for_session(table, session_id)
        .order_by(table.c.revision.desc())
        .limit(1)
    )


def snapshot_at_revision(session_id: str, revision: int) -> Select[tuple[int, str]]:
    """Select the session snapshot at the exact composite key."""
    return _snapshots_for_session(SESSION_REVISIONS, session_id).where(
        SESSION_REVISIONS.c.revision == revision,
    )


def _snapshots_for_session(table: Table, session_id: str) -> Select[tuple[int, str]]:
    return select(
        type_coerce(table.c.revision, Integer).label('revision'),
        type_coerce(table.c.snapshot, Text).label('snapshot'),
    ).where(table.c.session_id == session_id)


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


def decode_session(
    snapshot: str, session_id: str, revision: int
) -> ClarificationSession:
    """Decode a session and check its identity against the stored row."""
    payload = _snapshot_payloads.decode_object(
        snapshot, _snapshot_payloads.INVALID_SESSION
    )
    try:
        session = ClarificationSession.from_dict(cast(JsonObject, payload))
    except _snapshot_payloads.DECODE_ERRORS as error:
        raise StoredStateError(_snapshot_payloads.INVALID_SESSION) from error
    if session.session_id != session_id or session.revision != revision:
        fail(StoredStateError, _snapshot_payloads.INVALID_SESSION)
    return session


def save_session_revision(
    connection: Connection,
    session: ClarificationSession,
    payload: JsonObject,
    snapshot: str,
) -> None:
    """Append to saved history or replay a revision under the SQLite write lock."""
    session_id, revision = session.session_id, session.revision
    latest = connection.execute(
        latest_snapshot(SESSION_REVISIONS, session_id)
    ).one_or_none()
    if latest is not None and revision <= latest.revision:
        stored = (
            latest
            if revision == latest.revision
            else connection.execute(
                snapshot_at_revision(session_id, revision)
            ).one_or_none()
        )
        if stored is None or not _snapshot_payloads.matches_session_snapshot(
            stored.snapshot, snapshot, mode='session-revision'
        ):
            fail(PersistenceConflictError, 'conflicting revision in session_revisions')
        return
    if latest is not None and not _snapshot_payloads.extends_history(
        latest.snapshot, latest.revision, payload
    ):
        fail(PersistenceConflictError, 'conflicting session history')
    connection.execute(
        SESSION_REVISIONS.insert().values(
            session_id=session_id, revision=revision, snapshot=snapshot
        )
    )


def save_artifact_revision(
    connection: Connection,
    session_id: str,
    revision: int,
    snapshot: str,
) -> None:
    """Insert an artifact revision or verify that the stored snapshot matches it."""
    table = ARTIFACT_SNAPSHOTS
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
    if stored != snapshot:
        fail(PersistenceConflictError, f'conflicting revision in {table.name}')
