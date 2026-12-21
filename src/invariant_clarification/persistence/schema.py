"""SQLAlchemy Core definitions for the private SQLite database."""

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

from sqlalchemy import (
    Boolean,
    Column,
    Integer,
    MetaData,
    Table,
    Text,
    create_engine,
    inspect,
)
from sqlalchemy.engine import URL, Engine
from sqlalchemy.pool import NullPool

from invariant_clarification.domain.errors import PersistenceConflictError, fail
from invariant_clarification.persistence._native_snapshot import (
    read_native_snapshot_binding,
)
from invariant_clarification.persistence.workspace._native_artifacts import (
    NativeFileDigests,
)

_METADATA = MetaData()
_SESSION_ID = 'session_id'
SESSION_REVISIONS = Table(
    'session_revisions',
    _METADATA,
    Column(_SESSION_ID, Text, primary_key=True),
    Column('revision', Integer, primary_key=True),
    Column('snapshot', Text, nullable=False),
)
ARTIFACT_SNAPSHOTS = Table(
    'project_artifact_revisions',
    _METADATA,
    Column(_SESSION_ID, Text, primary_key=True),
    Column('revision', Integer, primary_key=True),
    Column('snapshot', Text, nullable=False),
)
PENDING_WRITES = Table(
    'pending_workspace_writes',
    _METADATA,
    Column(_SESSION_ID, Text, primary_key=True),
    Column('source_revision', Integer, nullable=False),
    Column('expected_managed_revision', Integer, nullable=False),
    Column('session_snapshot', Text, nullable=False),
    Column('artifact_snapshot', Text, nullable=False),
    Column('base_commit', Text, nullable=False),
    Column('commit_id', Text),
)
WORKSPACE_WRITE_OPERATIONS = Table(
    'pending_workspace_write_operations',
    _METADATA,
    Column(_SESSION_ID, Text, primary_key=True),
    Column('operation_id', Text, nullable=False, unique=True),
    Column('publication_started', Boolean, nullable=False),
)
MANAGED_REVISIONS = Table(
    'managed_artifact_revisions',
    _METADATA,
    Column('project_id', Text, primary_key=True),
    Column(_SESSION_ID, Text, primary_key=True),
    Column('revision', Integer, primary_key=True),
    Column('artifact_id', Text, primary_key=True),
    Column('kind', Text, nullable=False),
    Column('source_verification_set_revision', Integer, nullable=False),
    Column('status', Text, nullable=False),
    Column('payload', Text, nullable=False),
)


@dataclass(frozen=True, slots=True)
class WorkspaceWriteIntent:
    """Durable identity and Git base of an exact workspace transition."""

    expected_managed_revision: int
    base_commit: str
    bound_commit: str | None
    operation_id: str | None
    publication_started: bool | None
    artifact_snapshot: str | None = field(default=None, repr=False)

    @property
    def native_files(self) -> Mapping[str, NativeFileDigests] | None:
        """Read the exact file binding from the journal, never from a retry."""
        if self.artifact_snapshot is None:
            fail(PersistenceConflictError, 'native edit requires a journal payload')
        try:
            snapshot = json.loads(self.artifact_snapshot)
        except json.JSONDecodeError:
            fail(PersistenceConflictError, 'invalid native workspace journal payload')
        binding = read_native_snapshot_binding(snapshot)
        return None if binding is None else binding.files


def open_database(path: str | Path, *tables: Table) -> Engine:
    """Prepare missing tables without changing any existing SQLite table."""
    engine = create_engine(
        URL.create('sqlite+pysqlite', database=str(path)),
        hide_parameters=True,
        poolclass=NullPool,
    )
    with engine.begin() as connection:
        existing = inspect(connection).get_table_names()
        if any(table.name not in existing for table in tables):
            # Serialize first writers, then recheck under the SQLite write lock.
            connection.exec_driver_sql('BEGIN IMMEDIATE')
            _METADATA.create_all(connection, tables=tables)
    return engine


class SQLiteDatabase:
    """Bind the database location before lazily initializing its tables."""

    def __init__(self, path: str | Path, *tables: Table) -> None:
        """Resolve the path and retain the tables needed at first use."""
        self._path = Path(path).resolve()
        self._tables = tables

    @property
    def path(self) -> Path:
        """Return the resolved database path without opening an engine."""
        return self._path

    @cached_property
    def engine(self) -> Engine:
        """Return the initialized engine for the bound database."""
        return open_database(self._path, *self._tables)
