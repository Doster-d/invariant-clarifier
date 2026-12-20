"""SQLAlchemy Core definitions for the private SQLite database."""

from pathlib import Path

from sqlalchemy import (
    URL,
    Column,
    Engine,
    Integer,
    MetaData,
    Table,
    Text,
    create_engine,
)
from sqlalchemy.pool import NullPool
from sqlalchemy.schema import CreateTable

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


def open_database(path: str | Path, *tables: Table) -> Engine:
    """Prepare missing tables without changing any existing SQLite table."""
    engine = create_engine(
        URL.create('sqlite+pysqlite', database=str(path)),
        hide_parameters=True,
        poolclass=NullPool,
    )
    with engine.begin() as connection:
        for table in tables:
            connection.execute(CreateTable(table, if_not_exists=True))
    return engine
