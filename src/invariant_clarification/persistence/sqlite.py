"""Private SQLite persistence for deterministic clarification sessions."""

from __future__ import annotations

import json
import sqlite3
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


class SessionStore:
    """Persist complete session snapshots without exposing schema details."""

    def __init__(self, path: str | Path) -> None:
        """Create a store backed by the given SQLite path."""
        self._path: str = str(path)

    @Requirements('invariant-clarification:CORE_0005')
    def save(self, session: ClarificationSession) -> None:
        """Append a session revision unless it already exists."""
        snapshot = json.dumps(session.to_dict(), sort_keys=True)
        with sqlite3.connect(self._path) as connection:
            _create_schema(connection)
            connection.execute(
                'INSERT OR IGNORE INTO session_revisions '
                '(session_id, revision, snapshot) VALUES (?, ?, ?)',
                (session.session_id, session.revision, snapshot),
            )
            stored = connection.execute(
                'SELECT snapshot FROM session_revisions '
                'WHERE session_id = ? AND revision = ?',
                (session.session_id, session.revision),
            ).fetchone()
        if stored is not None and stored[0] != snapshot:
            fail(PersistenceConflictError, 'conflicting session revision')

    @Requirements('invariant-clarification:CORE_0005')
    def load(self, session_id: str) -> ClarificationSession:
        """Load the latest stored revision for a session."""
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

    def revisions(self, session_id: str) -> tuple[int, ...]:
        """Return stored revisions in ascending order for diagnostics."""
        with sqlite3.connect(self._path) as connection:
            _create_schema(connection)
            rows = connection.execute(
                'SELECT revision FROM session_revisions '
                'WHERE session_id = ? ORDER BY revision',
                (session_id,),
            ).fetchall()
        return tuple(row[0] for row in rows)
