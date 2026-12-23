"""Private SQLite persistence for deterministic clarification sessions."""

import json
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from reqstool_python_decorators.decorators.decorators import Requirements
from sqlalchemy import Connection, or_, select

from invariant_clarification.domain.errors import (
    PersistenceConflictError,
    RevisionConflictError,
    WorkspaceReconciliationError,
    fail,
)
from invariant_clarification.persistence import _session_snapshots, _snapshot_payloads
from invariant_clarification.persistence.schema import (
    ARTIFACT_SNAPSHOTS,
    MANAGED_REVISIONS,
    PENDING_WRITES,
    SESSION_REVISIONS,
    WORKSPACE_WRITE_OPERATIONS,
    SQLiteDatabase,
    WorkspaceWriteIntent,
)
from invariant_clarification.session import ClarificationSession

_SQLITE_MAX_REVISION = 0x7FFFFFFFFFFFFFFF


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
    mode = 'exact' if pending is None or pending.commit_id is None else 'bound-intent'
    if pending is None or not _snapshot_payloads.matches_session_snapshot(
        pending.session_snapshot,
        session_snapshot,
        mode=mode,
    ):
        fail(PersistenceConflictError, 'workspace session differs from pending intent')
    if pending.artifact_snapshot != json.dumps(artifacts, sort_keys=True):
        fail(PersistenceConflictError, 'workspace artifacts differ from pending intent')
    if pending.commit_id != commit_id:
        fail(PersistenceConflictError, 'workspace commit differs from pending intent')
    connection.execute(
        PENDING_WRITES.delete().where(PENDING_WRITES.c.session_id == session_id),
    )
    _delete_workspace_operation(connection, session_id)


def _reserve_workspace_write(
    connection: Connection,
    session: ClarificationSession,
    artifacts: Mapping[str, object],
    source_revision: int,
    base: tuple[int, str],
) -> WorkspaceWriteIntent:
    expected_managed_revision, base_commit = base
    artifact_snapshot = json.dumps(artifacts, sort_keys=True)
    operation_id = uuid4().hex
    connection.execute(
        PENDING_WRITES.insert().values(
            session_id=session.session_id,
            source_revision=source_revision,
            expected_managed_revision=expected_managed_revision,
            session_snapshot=json.dumps(session.to_dict(), sort_keys=True),
            artifact_snapshot=artifact_snapshot,
            base_commit=base_commit,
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
        expected_managed_revision=expected_managed_revision,
        base_commit=base_commit,
        bound_commit=None,
        operation_id=operation_id,
        publication_started=False,
        artifact_snapshot=artifact_snapshot,
    )


class SessionStore:
    """Persist immutable clarification-session and artifact snapshots in SQLite."""

    def __init__(self, path: str | Path) -> None:
        """Create a store backed by a SQLite database path."""
        self.database: SQLiteDatabase = SQLiteDatabase(
            path,
            SESSION_REVISIONS,
            ARTIFACT_SNAPSHOTS,
            MANAGED_REVISIONS,
            PENDING_WRITES,
            WORKSPACE_WRITE_OPERATIONS,
        )

    @Requirements(
        'invariant-clarification:CORE_0005',
        'invariant-clarification:CORE_APP_0003.2',
    )
    def load(
        self,
        session_id: str,
        *,
        revision: int | None = None,
    ) -> ClarificationSession:
        """Load a session snapshot without falling back from an exact revision.

        Args:
            session_id: Identifier of the session to restore.
            revision: Non-negative session revision, or None for the latest.

        Returns:
            The session represented by the selected stored revision.

        Raises:
            KeyError: If the requested snapshot does not exist.
            TypeError: If a supplied revision is not a non-negative integer.
            StoredStateError: If the stored session snapshot is malformed.
        """
        if revision is not None and (
            not isinstance(revision, int) or isinstance(revision, bool) or revision < 0
        ):
            fail(TypeError, 'non-negative revision integer required')
        # A larger revision cannot exist and cannot be bound as a SQLite INTEGER.
        if revision is not None and revision > _SQLITE_MAX_REVISION:
            fail(KeyError, 'unknown session revision')
        statement = (
            _session_snapshots.latest_snapshot(SESSION_REVISIONS, session_id)
            if revision is None
            else _session_snapshots.snapshot_at_revision(session_id, revision)
        )
        with self.database.engine.connect() as connection:
            stored = connection.execute(statement).one_or_none()
        if stored is None:
            subject = 'session' if revision is None else 'session revision'
            fail(KeyError, f'unknown {subject}')
        return _session_snapshots.decode_session(
            stored.snapshot, session_id, stored.revision
        )

    @Requirements('invariant-clarification:CORE_APP_0003.2')
    def load_project(
        self, session_id: str
    ) -> tuple[ClarificationSession, dict[str, object] | None]:
        """Read the latest session and its artifacts in the same statement.

        For a session-only revision, keep the prior artifact row's revision so
        callers can preserve native mode without treating prior evidence as current.

        Raises:
            KeyError: If no revision is stored for ``session_id``.
            StoredStateError: If a selected snapshot cannot be decoded.
        """
        with self.database.engine.connect() as connection:
            stored = connection.execute(
                _session_snapshots.project_snapshot(session_id)
            ).first()
        if stored is None:
            fail(KeyError, 'unknown session')
        session = _session_snapshots.decode_session(
            stored.snapshot, session_id, stored.revision
        )
        if stored.artifact_snapshot is None:
            return session, None
        return session, _snapshot_payloads.decode_artifacts(
            stored.artifact_snapshot, stored.artifact_revision
        )

    @Requirements(
        'invariant-clarification:CORE_0005',
        'invariant-clarification:CORE_APP_0003.1',
    )
    def save(self, session: ClarificationSession) -> None:
        """Append a session revision or replay an existing snapshot.

        Args:
            session: Session snapshot to store.

        Raises:
            PersistenceConflictError: If the snapshot conflicts with saved history.
        """
        payload = session.to_dict()
        snapshot = json.dumps(payload, sort_keys=True)
        with self.database.engine.begin() as connection:
            connection.exec_driver_sql('BEGIN IMMEDIATE')
            _session_snapshots.save_session_revision(
                connection, session, payload, snapshot
            )

    @Requirements('invariant-clarification:CORE_0005')
    def save_snapshot(
        self,
        session: ClarificationSession,
        artifacts: Mapping[str, object],
        *,
        workspace_commit_id: str | None = None,
        expected_revision: int | None = None,
    ) -> None:
        """Store the snapshots and finish a bound workspace write in one transaction."""
        with saving_snapshot(
            self.database,
            session,
            artifacts,
            workspace_commit_id=workspace_commit_id,
            expected_revision=expected_revision,
        ):
            return

    def load_artifacts(self, session_id: str) -> dict[str, object]:
        """Load the latest artifact-state snapshot and its stored revision."""
        with self.database.engine.connect() as connection:
            stored = connection.execute(
                _session_snapshots.latest_snapshot(ARTIFACT_SNAPSHOTS, session_id)
            ).first()
        if stored is None:
            fail(KeyError, 'unknown artifact revision')
        return _snapshot_payloads.decode_artifacts(stored.snapshot, stored.revision)

    def revisions(self, session_id: str) -> tuple[int, ...]:
        """Return stored revisions for a session in ascending order."""
        with self.database.engine.connect() as connection:
            return tuple(
                connection.scalars(
                    select(SESSION_REVISIONS.c.revision)
                    .where(SESSION_REVISIONS.c.session_id == session_id)
                    .order_by(SESSION_REVISIONS.c.revision),
                )
            )


@contextmanager
@Requirements(
    'invariant-clarification:CORE_APP_0003',
    'invariant-clarification:CORE_APP_0003.1',
)
def saving_snapshot(
    database: SQLiteDatabase,
    session: ClarificationSession,
    artifacts: Mapping[str, object],
    *,
    workspace_commit_id: str | None = None,
    expected_revision: int | None = None,
) -> Generator[Connection]:
    """Stage both snapshots, then share the transaction with the writer."""
    with database.engine.begin() as connection:
        connection.exec_driver_sql('BEGIN IMMEDIATE')
        if expected_revision is not None and expected_revision != connection.scalar(
            _session_snapshots.latest_snapshot(SESSION_REVISIONS, session.session_id)
        ):
            fail(RevisionConflictError, 'expected revision is no longer current')
        payload = session.to_dict()
        session_snapshot = json.dumps(payload, sort_keys=True)
        artifact_state = {**artifacts, 'revision': session.revision}
        if workspace_commit_id is not None:
            artifact_state['workspace_commit_id'] = workspace_commit_id
        artifact_snapshot = json.dumps(artifact_state, sort_keys=True)
        _finish_workspace_write(
            connection,
            session.session_id,
            session_snapshot,
            artifacts,
            workspace_commit_id,
        )
        _session_snapshots.save_session_revision(
            connection, session, payload, session_snapshot
        )
        _session_snapshots.save_artifact_revision(
            connection,
            session.session_id,
            session.revision,
            artifact_snapshot,
        )
        yield connection


class WorkspaceWriteJournal:
    """Reserve one workspace operation until the session snapshot is durable."""

    def __init__(self, path: str | Path | SQLiteDatabase) -> None:
        """Reuse the store's binding or initialize a standalone journal by path."""
        if isinstance(path, SQLiteDatabase):
            self._database = path
        else:
            self._database = SQLiteDatabase(
                path, SESSION_REVISIONS, PENDING_WRITES, WORKSPACE_WRITE_OPERATIONS
            )

    def is_pending(self, session_id: str) -> bool:
        """Return whether an operation reserves the next session revision."""
        with self._database.engine.connect() as connection:
            return _pending_write(connection, session_id) is not None

    def is_current(self, session_id: str, revision: int) -> bool:
        """Check freshness without loading the history or trusting a cached grant."""
        latest = (
            select(SESSION_REVISIONS.c.revision)
            .where(SESSION_REVISIONS.c.session_id == session_id)
            .order_by(SESSION_REVISIONS.c.revision.desc())
            .limit(1)
        )
        with self._database.engine.connect() as connection:
            return connection.scalar(latest) == revision

    def begin(
        self,
        session: ClarificationSession,
        artifacts: Mapping[str, object],
        *,
        source_revision: int,
        base: tuple[int, str] | None,
    ) -> WorkspaceWriteIntent:
        """Recover a matching intent, or reserve an operation at the supplied base."""
        with self._database.engine.begin() as connection:
            connection.exec_driver_sql('BEGIN IMMEDIATE')
            if source_revision != connection.scalar(
                _session_snapshots.latest_snapshot(
                    SESSION_REVISIONS, session.session_id
                ),
            ):
                fail(
                    RevisionConflictError,
                    'workspace operation starts at a stale revision',
                )
            pending = _pending_write(connection, session.session_id)
            if pending is None:
                if base is None:
                    fail(RevisionConflictError, 'workspace intent is no longer pending')
                return _reserve_workspace_write(
                    connection, session, artifacts, source_revision, base
                )
            # Legacy rows without an operation ID can only replay a bound commit.
            if pending.commit_id is None and pending.operation_id is None:
                fail(
                    WorkspaceReconciliationError,
                    'legacy workspace publication requires reconciliation',
                )
            session_snapshot = json.dumps(session.to_dict(), sort_keys=True)
            artifact_snapshot = json.dumps(artifacts, sort_keys=True)
            mode = 'exact' if pending.commit_id is None else 'bound-intent'
            if (
                pending.source_revision != source_revision
                or not _snapshot_payloads.matches_session_snapshot(
                    pending.session_snapshot,
                    session_snapshot,
                    mode=mode,
                )
                or pending.artifact_snapshot != artifact_snapshot
            ):
                fail(
                    PersistenceConflictError,
                    'workspace operation does not match pending intent',
                )
            return WorkspaceWriteIntent(
                expected_managed_revision=pending.expected_managed_revision,
                base_commit=pending.base_commit,
                bound_commit=pending.commit_id,
                operation_id=pending.operation_id,
                publication_started=pending.publication_started,
                artifact_snapshot=pending.artifact_snapshot,
            )

    def start_publication(self, session_id: str, operation_id: str) -> None:
        """Claim this exact operation before changing workspace files or Git."""
        with self._database.engine.begin() as connection:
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

    def bind_commit(
        self, session_id: str, operation_id: str | None, commit_id: str
    ) -> None:
        """Bind only the claimed operation, never a later intent for this session."""
        claimed = select(WORKSPACE_WRITE_OPERATIONS.c.session_id).where(
            WORKSPACE_WRITE_OPERATIONS.c.session_id == session_id,
            WORKSPACE_WRITE_OPERATIONS.c.operation_id == operation_id,
            WORKSPACE_WRITE_OPERATIONS.c.publication_started.is_(True),
        )
        with self._database.engine.begin() as connection:
            changed = connection.execute(
                PENDING_WRITES.update()
                .where(
                    PENDING_WRITES.c.session_id.in_(claimed),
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
        with self._database.engine.begin() as connection:
            removed = connection.execute(
                PENDING_WRITES.delete().where(
                    PENDING_WRITES.c.session_id == session_id,
                    PENDING_WRITES.c.commit_id.is_(None),
                    operation.exists(),
                )
            )
            if removed.rowcount:
                _delete_workspace_operation(connection, session_id)
