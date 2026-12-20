"""Private SQLite persistence for deterministic clarification sessions."""

from __future__ import annotations

import json
from collections.abc import Mapping
from functools import cached_property
from pathlib import Path
from uuid import uuid4

from reqstool_python_decorators.decorators.decorators import Requirements
from sqlalchemy import Connection, Engine, Table, or_, select
from sqlalchemy.dialects.sqlite import insert

from invariant_clarification.domain.errors import PersistenceConflictError, fail
from invariant_clarification.persistence.schema import (
    ARTIFACT_SNAPSHOTS,
    PENDING_WRITES,
    SESSION_REVISIONS,
    WORKSPACE_WRITE_OPERATIONS,
    WorkspaceWriteIntent,
    open_database,
)
from invariant_clarification.session import ClarificationSession


def _latest_snapshot(table: Table, session_id: str):
    return (
        select(table.c.revision, table.c.snapshot)
        .where(table.c.session_id == session_id)
        .order_by(table.c.revision.desc())
        .limit(1)
    )


def _save_revision(
    connection: Connection,
    table: Table,
    session_id: str,
    revision: int,
    snapshot: str,
) -> None:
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


def _pending_write(connection: Connection, session_id: str):
    return connection.execute(
        select(
            PENDING_WRITES,
            WORKSPACE_WRITE_OPERATIONS.c.operation_id,
            WORKSPACE_WRITE_OPERATIONS.c.publication_started,
        )
        .join(
            WORKSPACE_WRITE_OPERATIONS,
            PENDING_WRITES.c.session_id == WORKSPACE_WRITE_OPERATIONS.c.session_id,
            isouter=True,
        )
        .where(PENDING_WRITES.c.session_id == session_id),
    ).one_or_none()


def _delete_workspace_operation(connection: Connection, session_id: str) -> None:
    connection.execute(
        WORKSPACE_WRITE_OPERATIONS.delete().where(
            WORKSPACE_WRITE_OPERATIONS.c.session_id == session_id,
        ),
    )


def _finish_workspace_write(
    connection: Connection,
    session_id: str,
    session_snapshot: str,
    artifacts: Mapping[str, object],
    commit_id: str | None,
) -> None:
    pending = _pending_write(connection, session_id)
    if commit_id is None:
        if pending is not None:
            fail(PersistenceConflictError, 'workspace operation is pending')
        return
    if pending is None or pending.session_snapshot != session_snapshot:
        fail(PersistenceConflictError, 'workspace session differs from pending intent')
    if pending.artifact_snapshot != json.dumps(artifacts, sort_keys=True):
        fail(PersistenceConflictError, 'workspace artifacts differ from pending intent')
    if pending.commit_id != commit_id:
        fail(PersistenceConflictError, 'workspace commit differs from pending intent')
    connection.execute(
        PENDING_WRITES.delete().where(PENDING_WRITES.c.session_id == session_id),
    )
    _delete_workspace_operation(connection, session_id)


class SessionStore:
    """Persist immutable clarification-session and artifact snapshots in SQLite."""

    def __init__(self, path: str | Path) -> None:
        """Create a store backed by a SQLite database path."""
        self._path = path

    @Requirements('invariant-clarification:CORE_0005')
    def save(self, session: ClarificationSession) -> None:
        """Store a session revision unless it already exists.

        Args:
            session: Session snapshot to store.

        Raises:
            PersistenceConflictError: If the same revision has a different snapshot.
        """
        snapshot = json.dumps(session.to_dict(), sort_keys=True)
        with self._engine.begin() as connection:
            _save_revision(
                connection,
                SESSION_REVISIONS,
                session.session_id,
                session.revision,
                snapshot,
            )

    @Requirements('invariant-clarification:CORE_0005')
    def load(self, session_id: str) -> ClarificationSession:
        """Load the latest stored revision for a session.

        Args:
            session_id: Identifier of the session to restore.

        Returns:
            The session represented by the highest stored revision.

        Raises:
            KeyError: If no revision is stored for ``session_id``.
        """
        with self._engine.connect() as connection:
            stored = connection.execute(
                _latest_snapshot(SESSION_REVISIONS, session_id)
            ).first()
        if stored is None:
            fail(KeyError, 'unknown session')
        snapshot = json.loads(stored.snapshot)
        if not isinstance(snapshot, dict):
            fail(TypeError, 'object snapshot required')
        return ClarificationSession.from_dict(snapshot)

    def load_artifacts(self, session_id: str) -> dict[str, object]:
        """Load the latest persisted artifact revision."""
        with self._engine.connect() as connection:
            stored = connection.execute(
                _latest_snapshot(ARTIFACT_SNAPSHOTS, session_id)
            ).first()
        if stored is None:
            fail(KeyError, 'unknown artifact revision')
        snapshot = json.loads(stored.snapshot)
        if not isinstance(snapshot, dict):
            fail(TypeError, 'object artifact snapshot required')
        snapshot['revision'] = stored.revision
        return snapshot

    @Requirements('invariant-clarification:CORE_0005')
    def save_snapshot(
        self,
        session: ClarificationSession,
        artifacts: Mapping[str, object],
        *,
        workspace_commit_id: str | None = None,
    ) -> None:
        """Store the snapshots and finish a bound workspace write in one transaction."""
        session_snapshot = json.dumps(session.to_dict(), sort_keys=True)
        artifact_state = {**artifacts, 'revision': session.revision}
        if workspace_commit_id is not None:
            artifact_state['workspace_commit_id'] = workspace_commit_id
        artifact_snapshot = json.dumps(artifact_state, sort_keys=True)
        with self._engine.begin() as connection:
            connection.exec_driver_sql('BEGIN IMMEDIATE')
            _finish_workspace_write(
                connection,
                session.session_id,
                session_snapshot,
                artifacts,
                workspace_commit_id,
            )
            _save_revision(
                connection,
                SESSION_REVISIONS,
                session.session_id,
                session.revision,
                session_snapshot,
            )
            _save_revision(
                connection,
                ARTIFACT_SNAPSHOTS,
                session.session_id,
                session.revision,
                artifact_snapshot,
            )

    def revisions(self, session_id: str) -> tuple[int, ...]:
        """Return stored revisions for a session in ascending order."""
        with self._engine.connect() as connection:
            return tuple(
                connection.scalars(
                    select(SESSION_REVISIONS.c.revision)
                    .where(SESSION_REVISIONS.c.session_id == session_id)
                    .order_by(SESSION_REVISIONS.c.revision),
                )
            )

    @cached_property
    def _engine(self) -> Engine:
        return open_database(
            self._path,
            SESSION_REVISIONS,
            ARTIFACT_SNAPSHOTS,
            PENDING_WRITES,
            WORKSPACE_WRITE_OPERATIONS,
        )


class WorkspaceWriteJournal:
    """Reserve one workspace operation until the session snapshot is durable."""

    def __init__(self, path: str | Path) -> None:
        """Use the same database as the session store."""
        self._path = path

    def is_pending(self, session_id: str) -> bool:
        """Return whether an operation reserves the next session revision."""
        with self._engine.connect() as connection:
            return _pending_write(connection, session_id) is not None

    def begin(
        self,
        session: ClarificationSession,
        artifacts: Mapping[str, object],
        *,
        source_revision: int,
        base: tuple[int, str],
    ) -> WorkspaceWriteIntent:
        """Persist an operation before Git or recover its original intent."""
        session_snapshot = json.dumps(session.to_dict(), sort_keys=True)
        artifact_snapshot = json.dumps(artifacts, sort_keys=True)
        with self._engine.begin() as connection:
            connection.exec_driver_sql('BEGIN IMMEDIATE')
            if source_revision != connection.scalar(
                _latest_snapshot(SESSION_REVISIONS, session.session_id),
            ):
                fail(
                    PersistenceConflictError,
                    'workspace operation starts at a stale revision',
                )
            pending = _pending_write(connection, session.session_id)
            if pending is not None:
                if (
                    pending.source_revision != source_revision
                    or pending.session_snapshot != session_snapshot
                    or pending.artifact_snapshot != artifact_snapshot
                ):
                    fail(
                        PersistenceConflictError,
                        'workspace operation does not match pending intent',
                    )
                return WorkspaceWriteIntent(
                    pending.expected_managed_revision,
                    pending.base_commit,
                    pending.commit_id,
                    pending.operation_id,
                    pending.publication_started,
                    artifact_snapshot=pending.artifact_snapshot,
                )
            operation_id = uuid4().hex
            connection.execute(
                PENDING_WRITES.insert().values(
                    session_id=session.session_id,
                    source_revision=source_revision,
                    expected_managed_revision=base[0],
                    session_snapshot=session_snapshot,
                    artifact_snapshot=artifact_snapshot,
                    base_commit=base[1],
                ),
            )
            connection.execute(
                WORKSPACE_WRITE_OPERATIONS.insert().values(
                    session_id=session.session_id,
                    operation_id=operation_id,
                    publication_started=False,
                ),
            )
            return WorkspaceWriteIntent(
                base[0],
                base[1],
                None,
                operation_id,
                publication_started=False,
                artifact_snapshot=artifact_snapshot,
            )

    def start_publication(self, session_id: str, operation_id: str) -> None:
        """Claim this exact operation before changing workspace files or Git."""
        with self._engine.begin() as connection:
            changed = connection.execute(
                WORKSPACE_WRITE_OPERATIONS.update()
                .where(
                    WORKSPACE_WRITE_OPERATIONS.c.session_id == session_id,
                    WORKSPACE_WRITE_OPERATIONS.c.operation_id == operation_id,
                    WORKSPACE_WRITE_OPERATIONS.c.publication_started.is_(False),
                )
                .values(publication_started=True),
            )
            if changed.rowcount != 1:
                fail(
                    PersistenceConflictError, 'workspace publication is already claimed'
                )

    def bind_commit(self, session_id: str, commit_id: str) -> None:
        """Record the verified commit before persisting its managed revisions."""
        with self._engine.begin() as connection:
            changed = connection.execute(
                PENDING_WRITES.update()
                .where(
                    PENDING_WRITES.c.session_id == session_id,
                    or_(
                        PENDING_WRITES.c.commit_id.is_(None),
                        PENDING_WRITES.c.commit_id == commit_id,
                    ),
                )
                .values(commit_id=commit_id)
            )
            if changed.rowcount != 1:
                fail(
                    PersistenceConflictError,
                    'workspace commit differs from pending intent',
                )

    def cancel(
        self, session_id: str, operation_id: str, *, unstarted_only: bool = False
    ) -> None:
        """Release a verified rollback or an unclaimed operation."""
        operation = select(WORKSPACE_WRITE_OPERATIONS.c.session_id).where(
            WORKSPACE_WRITE_OPERATIONS.c.session_id == session_id,
            WORKSPACE_WRITE_OPERATIONS.c.operation_id == operation_id,
        )
        if unstarted_only:
            operation = operation.where(
                WORKSPACE_WRITE_OPERATIONS.c.publication_started.is_(False),
            )
        with self._engine.begin() as connection:
            removed = connection.execute(
                PENDING_WRITES.delete().where(
                    PENDING_WRITES.c.session_id == session_id,
                    PENDING_WRITES.c.commit_id.is_(None),
                    operation.exists(),
                )
            )
            if removed.rowcount:
                _delete_workspace_operation(connection, session_id)

    @cached_property
    def _engine(self) -> Engine:
        return open_database(
            self._path, SESSION_REVISIONS, PENDING_WRITES, WORKSPACE_WRITE_OPERATIONS
        )
