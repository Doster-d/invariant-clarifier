"""Private SQLite persistence for deterministic clarification sessions."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping
from pathlib import Path

from reqstool_python_decorators.decorators.decorators import Requirements

from invariant_clarification.domain.errors import PersistenceConflictError, fail
from invariant_clarification.session import ClarificationSession


def _create_schema(connection: sqlite3.Connection) -> None:
    connection.execute(
        'CREATE TABLE IF NOT EXISTS session_revisions ('
        'session_id TEXT NOT NULL, '
        'revision INTEGER NOT NULL, '
        'snapshot TEXT NOT NULL, '
        'PRIMARY KEY (session_id, revision))',
    )
    connection.execute(
        'CREATE TABLE IF NOT EXISTS project_artifact_revisions ('
        'session_id TEXT NOT NULL, '
        'revision INTEGER NOT NULL, '
        'snapshot TEXT NOT NULL, '
        'PRIMARY KEY (session_id, revision))',
    )


def _assert_snapshot(
    connection: sqlite3.Connection,
    query: str,
    query_args: tuple[object, ...],
    expected: str,
    message: str,
) -> None:
    """Reject a conflicting immutable snapshot."""
    stored = connection.execute(query, query_args).fetchone()
    if stored is not None and stored[0] != expected:
        fail(PersistenceConflictError, message)


class SessionStore:
    """Persist complete clarification-session snapshots in SQLite.

    Each ``save`` stores one session revision. Saving the same revision again
    is idempotent when its snapshot is unchanged and raises a conflict when the
    snapshot differs.
    """

    def __init__(self, path: str | Path) -> None:
        """Create a store backed by a SQLite database path.

        Args:
            path: Filesystem path for the SQLite database.
        """
        self._path: str = str(path)

    @Requirements('invariant-clarification:CORE_0005')
    def save(self, session: ClarificationSession) -> None:
        """Store a session revision unless it already exists.

        Args:
            session: Session snapshot to store.

        Raises:
            PersistenceConflictError: If the same revision has a different
                serialized snapshot.
        """
        snapshot = json.dumps(session.to_dict(), sort_keys=True)
        with sqlite3.connect(self._path) as connection:
            _create_schema(connection)
            connection.execute(
                'INSERT OR IGNORE INTO session_revisions '
                '(session_id, revision, snapshot) VALUES (?, ?, ?)',
                (session.session_id, session.revision, snapshot),
            )
            _assert_snapshot(
                connection,
                'SELECT snapshot FROM session_revisions '
                'WHERE session_id = ? AND revision = ?',
                (session.session_id, session.revision),
                snapshot,
                'conflicting session revision',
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
        with sqlite3.connect(self._path) as connection:
            _create_schema(connection)
            row = connection.execute(
                'SELECT snapshot FROM session_revisions '
                'WHERE session_id = ? ORDER BY revision DESC LIMIT 1',
                (session_id,),
            ).fetchone()
        if row is None:
            fail(KeyError, 'unknown session')
        snapshot = json.loads(row[0])
        if not isinstance(snapshot, dict):
            fail(TypeError, 'object snapshot required')
        return ClarificationSession.from_dict(snapshot)

    def save_artifacts(
        self,
        session_id: str,
        revision: int,
        state: Mapping[str, object],
    ) -> None:
        """Store one immutable artifact revision for a session."""
        snapshot_state = dict(state)
        snapshot_state['revision'] = revision
        snapshot = json.dumps(snapshot_state, sort_keys=True)
        with sqlite3.connect(self._path) as connection:
            _create_schema(connection)
            connection.execute(
                'INSERT OR IGNORE INTO project_artifact_revisions '
                '(session_id, revision, snapshot) VALUES (?, ?, ?)',
                (session_id, revision, snapshot),
            )
            _assert_snapshot(
                connection,
                'SELECT snapshot FROM project_artifact_revisions '
                'WHERE session_id = ? AND revision = ?',
                (session_id, revision),
                snapshot,
                'conflicting artifact revision',
            )

    def load_artifacts(self, session_id: str) -> dict[str, object]:
        """Load the latest persisted artifact revision."""
        with sqlite3.connect(self._path) as connection:
            _create_schema(connection)
            row = connection.execute(
                'SELECT revision, snapshot FROM project_artifact_revisions '
                'WHERE session_id = ? ORDER BY revision DESC LIMIT 1',
                (session_id,),
            ).fetchone()
        if row is None:
            fail(KeyError, 'unknown artifact revision')
        snapshot = json.loads(row[1])
        if not isinstance(snapshot, dict):
            fail(TypeError, 'object artifact snapshot required')
        snapshot['revision'] = row[0]
        return snapshot

    @Requirements('invariant-clarification:CORE_0005')
    def save_snapshot(
        self,
        session: ClarificationSession,
        artifacts: Mapping[str, object],
    ) -> None:
        """Store session and artifacts at one revision in one transaction."""
        session_snapshot = json.dumps(session.to_dict(), sort_keys=True)
        artifact_state = dict(artifacts)
        artifact_state['revision'] = session.revision
        artifact_snapshot = json.dumps(artifact_state, sort_keys=True)
        with sqlite3.connect(self._path) as connection:
            _create_schema(connection)
            connection.execute(
                'INSERT OR IGNORE INTO session_revisions '
                '(session_id, revision, snapshot) VALUES (?, ?, ?)',
                (session.session_id, session.revision, session_snapshot),
            )
            connection.execute(
                'INSERT OR IGNORE INTO project_artifact_revisions '
                '(session_id, revision, snapshot) VALUES (?, ?, ?)',
                (session.session_id, session.revision, artifact_snapshot),
            )
            _assert_snapshot(
                connection,
                'SELECT snapshot FROM session_revisions '
                'WHERE session_id = ? AND revision = ?',
                (session.session_id, session.revision),
                session_snapshot,
                'conflicting session revision',
            )
            _assert_snapshot(
                connection,
                'SELECT snapshot FROM project_artifact_revisions '
                'WHERE session_id = ? AND revision = ?',
                (session.session_id, session.revision),
                artifact_snapshot,
                'conflicting artifact revision',
            )

    def revisions(self, session_id: str) -> tuple[int, ...]:
        """Return stored revisions for a session in ascending order.

        Args:
            session_id: Identifier of the session to inspect.

        Returns:
            Tuple of stored revision numbers.
        """
        with sqlite3.connect(self._path) as connection:
            _create_schema(connection)
            rows = connection.execute(
                'SELECT revision FROM session_revisions '
                'WHERE session_id = ? ORDER BY revision',
                (session_id,),
            ).fetchall()
        return tuple(row[0] for row in rows)
