"""Exercise SQLite initialization across independent clients and existing data."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from functools import partial
from pathlib import Path
from threading import Barrier

from invariant_clarification import duplicate_removal_session
from invariant_clarification.persistence.sqlite import SessionStore

_CLIENT_TIMEOUT = 15


def _save_new_session(database: Path, ready: Barrier, identifier: str) -> None:
    session, _ = duplicate_removal_session(session_id=identifier)
    store = SessionStore(database)
    ready.wait(timeout=10)
    store.save(session)


def test_first_clients_share_one_database(tmp_path: Path) -> None:
    """Two independent first writes must both survive concurrent initialization."""
    database = tmp_path / 'new.sqlite3'
    identifiers = ('first', 'second')
    save = partial(_save_new_session, database, Barrier(len(identifiers)))
    with ThreadPoolExecutor(max_workers=len(identifiers)) as pool:
        tuple(pool.map(save, identifiers, timeout=_CLIENT_TIMEOUT))

    reopened = SessionStore(database)
    assert tuple(reopened.load(key).session_id for key in identifiers) == identifiers


def test_reopen_reads_last_committed_session(tmp_path: Path) -> None:
    """A complete schema must not take a write lock just to open an existing session."""
    database = tmp_path / 'existing.sqlite3'
    session, _ = duplicate_removal_session()
    SessionStore(database).save(session)
    with closing(sqlite3.connect(database)) as writer:
        writer.execute('BEGIN IMMEDIATE')
        writer.execute('DELETE FROM session_revisions')
        restored = SessionStore(database).load(session.session_id)
        assert restored.to_dict() == session.to_dict()
