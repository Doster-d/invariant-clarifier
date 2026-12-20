"""Managed, immutable project artifact revisions."""

# flake8: noqa: WPS210, WPS211, WPS213, WPS214, WPS221, WPS231, WPS527, WPS602
from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import cached_property
from pathlib import Path
from stat import S_IMODE
from tempfile import NamedTemporaryFile
from typing import Protocol, runtime_checkable

from sqlalchemy import func, select
from sqlalchemy.engine import Connection, Engine

from invariant_clarification.domain.errors import PersistenceConflictError, fail
from invariant_clarification.persistence.schema import (
    MANAGED_REVISIONS,
    WorkspaceWriteIntent,
    open_database,
)
from invariant_clarification.service._native_artifacts import (
    NATIVE_FILES,
    PROJECTION_DIRECTORY,
    NativeArtifactEdit,
    NativeFileDigests,
    NativeWorkspace,
    native_file_metadata,
    read_native_file_metadata,
    read_native_target,
)

__all__ = (  # noqa: WPS410 - declare the stable repository interface
    'ArtifactRecord',
    'ArtifactRepository',
    'ArtifactRevision',
    'NativeArtifactEdit',
    'SQLiteArtifactRepository',
    'WorkspaceArtifactRepository',
    'WorkspaceWriteRejectedError',
    'native_file_metadata',
)

_ALLOWED_KINDS = (
    'requirement',
    'verification',
    'change',
    'decision',
    'authorization',
)
_NATIVE_FORMAT_KEY = 'native_files_format'
_NATIVE_FORMAT = 'sha256-v1'
_SQLITE_SUFFIXES = ('', '-journal', '-shm', '-wal')
_PUBLICATION_HOOKS = (
    'pre-commit',
    'prepare-commit-msg',
    'commit-msg',
    'post-commit',
    'post-index-change',
    'reference-transaction',
    'pre-auto-gc',
)


@dataclass(frozen=True, slots=True)
class ArtifactRecord:
    """One immutable, named project artifact revision."""

    artifact_id: str
    kind: str
    project_id: str
    session_id: str
    revision: int
    source_verification_set_revision: int
    status: str

    payload: Mapping[str, object]
    commit_id: str | None = None
    changed_paths: tuple[str, ...] = ()

    @property
    def revision_id(self) -> str:
        """Return the stable identifier for this artifact revision."""
        return f'{self.artifact_id}:{self.revision}'


ArtifactRevision = ArtifactRecord


@runtime_checkable
class ArtifactRepository(Protocol):
    """Store managed project artifact revisions behind an adapter."""

    def apply_revision(  # noqa: PLR0913
        self,
        *,
        project_id: str,
        session_id: str,
        revision: int,
        expected_revision: int,
        source_verification_set_revision: int,
        artifacts: Mapping[str, Mapping[str, object]],
    ) -> tuple[ArtifactRecord, ...]:
        """Apply one immutable artifact revision or raise a conflict."""

    def load_latest(
        self,
        *,
        project_id: str,
        session_id: str,
    ) -> tuple[ArtifactRecord, ...]:
        """Load the latest managed artifact revision for a session."""


class SQLiteArtifactRepository:
    """Record artifact revisions in SQLite without editing project files.

    This default adapter records project artifact revisions only. It does not
    mutate OpenSpec files or any other repository files.
    """

    def __init__(self, path: str | Path) -> None:
        """Create a repository backed by ``path``."""
        self._path = str(path)

    @cached_property
    def _engine(self) -> Engine:
        return open_database(self._path, MANAGED_REVISIONS)

    def apply_revision(  # noqa: PLR0913
        self,
        *,
        project_id: str,
        session_id: str,
        revision: int,
        expected_revision: int,
        source_verification_set_revision: int,
        artifacts: Mapping[str, Mapping[str, object]],
    ) -> tuple[ArtifactRecord, ...]:
        """Apply one immutable artifact revision atomically."""
        requested = self._records(
            project_id=project_id,
            session_id=session_id,
            revision=revision,
            source_verification_set_revision=source_verification_set_revision,
            artifacts=artifacts,
        )
        with self._engine.begin() as connection:
            # Lock before reading so competing writes cannot pass the same check.
            connection.exec_driver_sql('BEGIN IMMEDIATE')
            existing = self._read_revision(
                connection,
                project_id=project_id,
                session_id=session_id,
                revision=revision,
            )
            if existing:
                if self._canonical(existing) != self._canonical(requested):
                    fail(PersistenceConflictError, 'conflicting artifact revision')
                return existing
            latest = self._latest_revision(connection, project_id, session_id)
            if latest != expected_revision:
                fail(
                    PersistenceConflictError,
                    'expected artifact revision does not match current revision',
                )
            if revision <= expected_revision:
                fail(PersistenceConflictError, 'stale artifact revision')
            connection.execute(
                MANAGED_REVISIONS.insert(),
                [
                    {
                        'project_id': record.project_id,
                        'session_id': record.session_id,
                        'revision': record.revision,
                        'artifact_id': record.artifact_id,
                        'kind': record.kind,
                        'source_verification_set_revision': (
                            record.source_verification_set_revision
                        ),
                        'status': record.status,
                        'payload': self._payload_json(record.payload),
                    }
                    for record in requested
                ],
            )
        return requested

    def load_latest(
        self,
        *,
        project_id: str,
        session_id: str,
    ) -> tuple[ArtifactRecord, ...]:
        """Load and validate the latest managed artifact revision."""
        with self._engine.connect() as connection:
            latest = self._latest_revision(connection, project_id, session_id)
            if latest == 0:
                fail(KeyError, 'unknown managed artifact revision')
            records = self._read_revision(
                connection,
                project_id=project_id,
                session_id=session_id,
                revision=latest,
            )
        if not records:
            fail(KeyError, 'unknown managed artifact revision')
        source_revisions = {
            record.source_verification_set_revision for record in records
        }
        if len(source_revisions) != 1:
            fail(ValueError, 'artifact revision binding mismatch')
        return records

    @staticmethod
    def _latest_revision(
        connection: Connection,
        project_id: str,
        session_id: str,
    ) -> int:
        columns = MANAGED_REVISIONS.c
        latest = connection.scalar(
            select(func.max(columns.revision)).where(
                columns.project_id == project_id,
                columns.session_id == session_id,
            ),
        )
        return 0 if latest is None else int(latest)

    @staticmethod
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
                columns.revision,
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
        records: list[ArtifactRecord] = []
        for row in rows:
            payload = json.loads(row.payload)
            if not isinstance(payload, dict):
                fail(TypeError, 'artifact payload object required')
            records.append(
                ArtifactRecord(
                    artifact_id=row.artifact_id,
                    kind=row.kind,
                    project_id=project_id,
                    session_id=session_id,
                    revision=int(row.revision),
                    source_verification_set_revision=int(
                        row.source_verification_set_revision,
                    ),
                    status=row.status,
                    payload=payload,
                ),
            )
        return tuple(records)

    @classmethod
    def _records(  # noqa: C901
        cls,
        *,
        project_id: str,
        session_id: str,
        revision: int,
        source_verification_set_revision: int,
        artifacts: Mapping[str, Mapping[str, object]],
    ) -> tuple[ArtifactRecord, ...]:
        if not project_id or not session_id:
            fail(ValueError, 'project and session identifiers required')
        if revision < 1 or source_verification_set_revision < 1:
            fail(ValueError, 'positive artifact revisions required')
        if not artifacts:
            fail(ValueError, 'artifact records required')
        records: list[ArtifactRecord] = []
        seen_ids: set[str] = set()
        for kind, source in artifacts.items():
            if kind not in _ALLOWED_KINDS:
                fail(ValueError, 'unsupported artifact kind')
            if not isinstance(source, Mapping):
                fail(TypeError, 'artifact record mapping required')
            artifact_id = source.get('artifact_id')
            status = source.get('status')
            payload = source.get('payload')
            if not isinstance(artifact_id, str) or not artifact_id:
                fail(ValueError, 'artifact identifier required')
            if artifact_id in seen_ids:
                fail(ValueError, 'artifact identifiers must be unique')
            if not isinstance(status, str) or not status:
                fail(ValueError, 'artifact status required')
            if not isinstance(payload, Mapping):
                fail(TypeError, 'artifact payload mapping required')
            seen_ids.add(artifact_id)
            cls._payload_json(payload)
            records.append(
                ArtifactRecord(
                    artifact_id=artifact_id,
                    kind=kind,
                    project_id=project_id,
                    session_id=session_id,
                    revision=revision,
                    source_verification_set_revision=source_verification_set_revision,
                    status=status,
                    payload=dict(payload),
                ),
            )
        return tuple(
            sorted(
                records,
                key=lambda record: (record.kind, record.artifact_id),
            ),
        )

    @staticmethod
    def _payload_json(payload: Mapping[str, object]) -> str:
        try:
            return json.dumps(payload, sort_keys=True, separators=(',', ':'))
        except (TypeError, ValueError) as error:
            fail(TypeError, f'JSON artifact payload required: {error}')

    @staticmethod
    def _canonical(records: Sequence[ArtifactRecord]) -> tuple[str, ...]:
        return tuple(
            json.dumps(
                {
                    'artifact_id': record.artifact_id,
                    'kind': record.kind,
                    'project_id': record.project_id,
                    'session_id': record.session_id,
                    'revision': record.revision,
                    'source_verification_set_revision': (
                        record.source_verification_set_revision
                    ),
                    'status': record.status,
                    'payload': record.payload,
                },
                sort_keys=True,
                separators=(',', ':'),
            )
            for record in records
        )


class WorkspaceWriteRejectedError(PersistenceConflictError):
    """The operation left no managed commit or uncommitted managed changes."""


class WorkspaceArtifactRepository:
    """Persist artifact revisions and project them into a local Git workspace."""

    _MANAGED_DIRECTORY = PROJECTION_DIRECTORY
    _CURRENT_PATH = _MANAGED_DIRECTORY / 'current.json'

    def __init__(
        self,
        project_root: str | Path,
        sqlite_repository: ArtifactRepository | str | Path | None = None,
        *,
        sqlite_path: str | Path | None = None,
    ) -> None:
        """Create a workspace adapter around an existing artifact repository."""
        if isinstance(sqlite_repository, (str, Path)):
            if sqlite_path is not None:
                fail(ValueError, 'choose sqlite repository or sqlite path')
            sqlite_path = sqlite_repository
            sqlite_repository = None
        if sqlite_repository is not None and sqlite_path is not None:
            fail(ValueError, 'choose sqlite repository or sqlite path')
        self._project_root = Path(project_root).resolve()
        self._repository = sqlite_repository or SQLiteArtifactRepository(
            sqlite_path or self._project_root / 'invariant.sqlite3',
        )
        self._native = NativeWorkspace(self._project_root, self._git_bytes)
        self._database_path = (
            Path(self._repository._path).resolve()  # noqa: SLF001
            if isinstance(self._repository, SQLiteArtifactRepository)
            else None
        )

    def apply_revision(  # noqa: C901, PLR0913
        self,
        *,
        project_id: str,
        session_id: str,
        revision: int,
        expected_revision: int,
        source_verification_set_revision: int,
        artifacts: Mapping[str, Mapping[str, object]],
        recovery: WorkspaceWriteIntent | None = None,
        start_publication: Callable[[], None] | None = None,
        bind_commit: Callable[[str], None] | None = None,
        native_edits: Sequence[NativeArtifactEdit] | None = None,
    ) -> tuple[ArtifactRecord, ...]:
        """Apply one revision and commit its projections and approved native edits."""
        edits = tuple(native_edits) if native_edits is not None else ()
        metadata = None
        if native_edits is not None:
            if (
                recovery is None
                or not recovery.operation_id
                or recovery.expected_managed_revision != expected_revision
                or start_publication is None
                or bind_commit is None
            ):
                fail(
                    PersistenceConflictError,
                    'native edit requires a bound write intent',
                )
            metadata = native_file_metadata(edits)
            self._assert_native_intent(recovery, metadata)
            self._assert_native_database_scope(metadata)
        artifacts = self._with_native_metadata(artifacts, metadata)
        requested = SQLiteArtifactRepository._records(  # noqa: SLF001
            project_id=project_id,
            session_id=session_id,
            revision=revision,
            source_verification_set_revision=source_verification_set_revision,
            artifacts=artifacts,
        )
        projections = self._expected_projections(requested)
        if metadata is not None:
            self._assert_native_status_policy((*projections, *metadata))
        head = self._assert_clean_workspace()
        action = self._reflog_action(recovery)
        latest = self._load_latest_or_none(project_id, session_id)
        for path in projections:
            self._assert_owned_path(self._project_root / path)
        pointer = self._project_root / self._CURRENT_PATH
        requested_pointer = projections[self._relative(self._CURRENT_PATH)]
        if pointer.is_file() and pointer.read_bytes() == requested_pointer.encode(
            'utf-8'
        ):
            if metadata is not None and (
                recovery is None or recovery.publication_started is not True
            ):
                fail(PersistenceConflictError, 'native publication was not recorded')
            commit_id, changed_paths = self._commit_metadata(requested)
            self._bind_workspace_commit(commit_id, recovery, action, bind_commit)
            stored = self._repository.apply_revision(
                project_id=project_id,
                session_id=session_id,
                revision=revision,
                expected_revision=expected_revision,
                source_verification_set_revision=source_verification_set_revision,
                artifacts=artifacts,
            )
            return self._with_commit_metadata(stored, commit_id, changed_paths)
        if latest:
            self._commit_metadata(latest)
        elif pointer.exists():
            fail(PersistenceConflictError, 'managed workspace pointer is divergent')
        if (latest[0].revision if latest else 0) != expected_revision:
            fail(
                PersistenceConflictError,
                'expected artifact revision does not match current revision',
            )
        if revision <= expected_revision:
            fail(PersistenceConflictError, 'stale artifact revision')
        if recovery is not None:
            self._assert_pending_base(recovery, head)
        self._commit_projections(
            head,
            revision,
            projections,
            edits=edits,
            action=action,
            start_publication=start_publication,
        )
        commit_id, changed_paths = self._commit_metadata(requested)
        self._bind_workspace_commit(commit_id, recovery, action, bind_commit)
        stored = self._repository.apply_revision(
            project_id=project_id,
            session_id=session_id,
            revision=revision,
            expected_revision=expected_revision,
            source_verification_set_revision=source_verification_set_revision,
            artifacts=artifacts,
        )
        return self._with_commit_metadata(stored, commit_id, changed_paths)

    @staticmethod
    def _assert_native_intent(
        recovery: WorkspaceWriteIntent,
        metadata: Mapping[str, NativeFileDigests],
    ) -> None:
        if recovery.artifact_snapshot is None:
            fail(PersistenceConflictError, 'native edit requires a journal payload')
        try:
            snapshot = json.loads(recovery.artifact_snapshot)
        except json.JSONDecodeError:
            fail(PersistenceConflictError, 'invalid native workspace journal payload')
        prepared = (
            snapshot.get('native_preparation') if isinstance(snapshot, dict) else None
        )
        if not isinstance(prepared, dict) or prepared.get(NATIVE_FILES) != metadata:
            fail(PersistenceConflictError, 'native edits differ from durable journal')

    def _assert_native_database_scope(
        self,
        metadata: Mapping[str, NativeFileDigests],
    ) -> None:
        database = self._database_path
        if database is None:
            fail(PersistenceConflictError, 'native edit requires SQLite state')
        reserved = tuple(
            database.with_name(f'{database.name}{suffix}')
            for suffix in _SQLITE_SUFFIXES
        )
        for path in metadata:
            target = self._project_root / path
            if any(_overlaps_path(target, state_file) for state_file in reserved):
                fail(
                    PersistenceConflictError,
                    'native edit overlaps SQLite workspace state',
                )

    @staticmethod
    def _with_native_metadata(
        artifacts: Mapping[str, Mapping[str, object]],
        metadata: Mapping[str, NativeFileDigests] | None,
    ) -> Mapping[str, Mapping[str, object]]:
        change = artifacts.get('change', {})
        payload = change.get('payload') if isinstance(change, Mapping) else None
        if metadata is None:
            if isinstance(payload, Mapping) and _NATIVE_FORMAT_KEY in payload:
                fail(
                    PersistenceConflictError, 'native metadata requires explicit edits'
                )
            return artifacts
        if not isinstance(payload, Mapping):
            fail(PersistenceConflictError, 'native edit requires a change artifact')
        if NATIVE_FILES in payload and payload[NATIVE_FILES] != metadata:
            fail(PersistenceConflictError, 'native edit differs from change metadata')
        if payload.get(_NATIVE_FORMAT_KEY, _NATIVE_FORMAT) != _NATIVE_FORMAT:
            fail(PersistenceConflictError, 'unsupported native metadata format')
        return {
            **artifacts,
            'change': {
                **change,
                'payload': {
                    **payload,
                    _NATIVE_FORMAT_KEY: _NATIVE_FORMAT,
                    NATIVE_FILES: metadata,
                },
            },
        }

    def workspace_head(self, *, native: bool = False) -> str:
        """Return the base commit if the managed workspace is clean."""
        if native:
            self._assert_native_status_policy()
        return self._assert_clean_workspace()

    @staticmethod
    def _reflog_action(recovery: WorkspaceWriteIntent | None) -> str | None:
        if recovery is None or recovery.operation_id is None:
            return None
        return f'invariant-write:{recovery.operation_id}'

    def _reflog_witnesses(self, action: str) -> list[str]:
        prefix = f'{action}: '
        entries = self._git(
            'reflog',
            'show',
            '--fixed-strings',
            f'--grep-reflog={prefix}',
            '--format=%H%x09%gs',
            'HEAD',
            exact=True,
        )
        return [
            commit
            for commit, _, subject in (
                line.partition('\t') for line in entries.splitlines()
            )
            if subject.startswith(prefix)
        ]

    def _assert_pending_base(self, recovery: WorkspaceWriteIntent, head: str) -> None:
        if recovery.base_commit != head or recovery.bound_commit is not None:
            fail(PersistenceConflictError, 'workspace HEAD differs from pending base')
        # A started operation may have published even if HEAD and its reflog were reset.
        if recovery.publication_started is not False:
            fail(PersistenceConflictError, 'pending workspace publication is uncertain')

    def _bind_workspace_commit(
        self,
        commit_id: str,
        recovery: WorkspaceWriteIntent | None,
        action: str | None,
        bind_commit: Callable[[str], None] | None,
    ) -> None:
        if recovery is not None:
            parents = self._git('show', '--no-patch', '--format=%P', commit_id)
            bound = recovery.bound_commit
            if parents != recovery.base_commit or (
                bound is not None and bound != commit_id
            ):
                fail(
                    PersistenceConflictError,
                    'workspace commit differs from pending intent',
                )
            if bound is None and (
                action is None or self._reflog_witnesses(action) != [commit_id]
            ):
                fail(
                    PersistenceConflictError,
                    'workspace Git reflog does not prove the pending commit',
                )
        if bind_commit is not None:
            bind_commit(commit_id)

    def load_latest(
        self,
        *,
        project_id: str,
        session_id: str,
    ) -> tuple[ArtifactRecord, ...]:
        """Load the latest SQLite revision and attach local commit metadata."""
        records = self._repository.load_latest(
            project_id=project_id,
            session_id=session_id,
        )
        commit_id, changed_paths = self._commit_metadata(records)
        return self._with_commit_metadata(records, commit_id, changed_paths)

    def _load_latest_or_none(
        self,
        project_id: str,
        session_id: str,
    ) -> tuple[ArtifactRecord, ...]:
        try:
            return self._repository.load_latest(
                project_id=project_id,
                session_id=session_id,
            )
        except KeyError:
            return ()

    def _assert_clean_workspace(self) -> str:
        head = self._git_head()
        if self._status_paths():
            fail(PersistenceConflictError, 'managed workspace has pre-existing changes')
        return head

    def _git_head(self) -> str:
        self._assert_worktree_root()
        return self._git('rev-parse', 'HEAD')

    def _assert_worktree_root(self) -> None:
        git_root = Path(self._git('rev-parse', '--show-toplevel')).resolve()
        if git_root != self._project_root:
            fail(PersistenceConflictError, 'project root must be the Git worktree root')

    def _status_paths(self, paths: Sequence[str] = ()) -> set[str]:
        output = self._git_bytes(
            'status',
            '--porcelain=v1',
            '-z',
            '--no-renames',
            '--untracked-files=all',
            '--ignore-submodules=none',
            '--',
            *(paths or (self._relative(self._MANAGED_DIRECTORY),)),
        )
        return {
            row[3:].decode('utf-8', errors='surrogateescape')
            for row in output.split(b'\x00')
            if row
        }

    def _commit_metadata(  # noqa: C901
        self,
        records: Sequence[ArtifactRecord],
    ) -> tuple[str, tuple[str, ...]]:
        self._assert_worktree_root()
        projections = self._expected_projections(records)
        native = self._stored_native_metadata(records)
        changes = (
            path
            for path, digests in native.items()
            if digests['before_sha256'] != digests['after_sha256']
        )
        paths = tuple(sorted((*projections, *changes)))
        if native:
            self._assert_native_status_policy((*projections, *native))
        if self._status_paths():
            fail(PersistenceConflictError, 'managed workspace has pre-existing changes')
        for path, content in projections.items():
            target = self._project_root / path
            self._assert_owned_path(target)
            if not target.is_file() or target.read_bytes() != content.encode('utf-8'):
                fail(PersistenceConflictError, 'managed projection content mismatch')
        commit_id = self._git(
            'log',
            '-1',
            '--format=%H',
            '--',
            self._relative(self._CURRENT_PATH),
        )
        if not commit_id:
            fail(PersistenceConflictError, 'managed projection commit missing')
        parent = self._commit_parent(commit_id)
        if self._committed_paths(parent, commit_id) != set(paths):
            fail(PersistenceConflictError, 'managed commit paths differ from revision')
        if self._git(
            'diff',
            '--name-only',
            commit_id,
            'HEAD',
            '--',
            self._relative(self._MANAGED_DIRECTORY),
        ):
            fail(PersistenceConflictError, 'committed managed tree changed')
        for path, content in projections.items():
            if self._git('show', f'{commit_id}:{path}', exact=True) != content:
                fail(PersistenceConflictError, 'committed projection content mismatch')
        if native:
            self._native.assert_commit(commit_id, parent, native)
            if self._status_paths(tuple(native)):
                fail(
                    PersistenceConflictError,
                    'native workspace has pre-existing changes',
                )
        return commit_id, paths

    @staticmethod
    def _stored_native_metadata(
        records: Sequence[ArtifactRecord],
    ) -> dict[str, NativeFileDigests]:
        for record in records:
            if record.kind == 'change' and _NATIVE_FORMAT_KEY in record.payload:
                if record.payload[_NATIVE_FORMAT_KEY] != _NATIVE_FORMAT:
                    fail(PersistenceConflictError, 'invalid native metadata format')
                return read_native_file_metadata(record.payload.get(NATIVE_FILES))
        return {}

    def _commit_projections(  # noqa: C901, PLR0913
        self,
        head: str,
        revision: int,
        projections: Mapping[str, str],
        *,
        edits: Sequence[NativeArtifactEdit],
        action: str | None,
        start_publication: Callable[[], None] | None,
    ) -> None:
        native_paths = tuple(edit.path for edit in edits)
        changes = tuple(edit for edit in edits if edit.before != edit.after)
        paths = tuple(sorted((*projections, *(edit.path for edit in changes))))
        policy_paths = (*projections, *native_paths)
        if edits:
            self._assert_native_git_policy(policy_paths)
            self._native.assert_baselines(head, edits)
            if self._status_paths(native_paths):
                fail(
                    PersistenceConflictError,
                    'native workspace has pre-existing changes',
                )
        previous_pointer = self._preflight_write(head, tuple(projections), native_paths)
        if start_publication is not None:
            start_publication()
        self._native.assert_worktree_baselines(edits)
        staging_started = False
        written: dict[str, bytes] = {}
        written_native: dict[str, int | None] = {}
        created_directories: list[Path] = []
        try:
            for path, content in projections.items():
                value = content.encode('utf-8')
                self._write_projection(self._project_root / path, value)
                written[path] = value
            for edit in changes:
                target = self._native.target(edit.path)
                self._create_native_parents(target, created_directories)
                mode = None if edit.before is None else S_IMODE(target.stat().st_mode)
                self._replace_file(
                    target,
                    edit.after,
                    mode=mode,
                    create=edit.before is None,
                )
                written_native[edit.path] = mode
            if edits:
                self._assert_native_git_policy(policy_paths)
            if self._git_head() != head or self._status_paths() != projections.keys():
                fail(PersistenceConflictError, 'managed workspace changed unexpectedly')
            staging_started = True
            self._stage_workspace_write(paths, projections, edits)
            self._git(
                'commit',
                '--quiet',
                '-m',
                f'chore: apply artifact revision {revision}',
                '--',
                *paths,
                reflog_action=action,
            )
        except (OSError, RuntimeError) as error:
            if self._git_head() != head:
                raise
            self._restore_projections(written, previous_pointer)
            self._restore_native(changes, written_native, created_directories)
            if edits:
                self._assert_native_status_policy(policy_paths)
            if staging_started:
                self._restore_index(head, paths)
            self._native.assert_baselines(head, edits)
            if self._status_paths() or (edits and self._status_paths(native_paths)):
                raise
            raise WorkspaceWriteRejectedError(str(error)) from error

    def _stage_workspace_write(
        self,
        paths: Sequence[str],
        projections: Mapping[str, str],
        edits: Sequence[NativeArtifactEdit],
    ) -> None:
        self._git('add', '--', *paths)
        if edits:
            self._native.assert_staged(edits)
            self._assert_staged_projections(projections)

    def _restore_index(self, head: str, paths: tuple[str, ...]) -> None:
        output = self._git_bytes(
            'diff',
            '--cached',
            '--name-only',
            '--no-renames',
            '-z',
            head,
            '--',
            *paths,
        )
        staged = tuple(
            row.decode('utf-8', errors='surrogateescape')
            for row in output.split(b'\x00')
            if row
        )
        if set(staged).difference(paths):
            fail(PersistenceConflictError, 'cannot restore an unexpected index entry')
        if staged:
            self._git('restore', '--staged', '--source', head, '--', *staged)

    def _preflight_write(
        self,
        head: str,
        projections: tuple[str, ...],
        native_paths: tuple[str, ...],
    ) -> bytes | None:
        error_type = (
            PersistenceConflictError if native_paths else WorkspaceWriteRejectedError
        )
        # check-ignore accepts pathnames, not Git's literal pathspec magic.
        # A leading ./ also keeps a pathname starting with ':' literal.
        destinations = tuple(f'./{path}' for path in (*projections, *native_paths))
        if self._git('check-ignore', '--', *destinations, allow_missing=True):
            fail(error_type, 'workspace write destination is ignored')
        pointer = self._relative(self._CURRENT_PATH)
        for path in projections:
            if path != pointer and (self._project_root / path).exists():
                fail(error_type, 'immutable artifact projection exists')
        if self._git_head() != head:
            fail(
                PersistenceConflictError, 'workspace HEAD changed during artifact apply'
            )
        previous = self._project_root / pointer
        return previous.read_bytes() if previous.is_file() else None

    def _assert_native_fsmonitor(self) -> None:
        # An external monitor could execute during even a read-only Git status.
        try:
            setting = self._git(
                'config',
                '--type=bool',
                '--get',
                'core.fsmonitor',
                allow_missing=True,
            )
        except RuntimeError:
            fail(PersistenceConflictError, 'Git fsmonitor blocks native writes')
        if setting not in {'', 'false'}:
            fail(PersistenceConflictError, 'Git fsmonitor blocks native writes')

    def _assert_native_git_policy(self, paths: Sequence[str]) -> None:
        """Reject Git policies that can modify the verified candidate during commit."""
        self._assert_native_status_policy(paths)
        if self._git('config', '--get-regexp', r'^hook\.', allow_missing=True):
            fail(PersistenceConflictError, 'configured Git hooks block native writes')
        resolved = self._git('rev-parse', '--git-path', 'hooks', exact=True)
        hooks_dir = self._project_root / resolved.removesuffix('\n')
        for hook in _PUBLICATION_HOOKS:
            if os.access(hooks_dir / hook, os.X_OK):
                fail(PersistenceConflictError, f'Git hook {hook} blocks native writes')

    def _assert_native_status_policy(self, paths: Sequence[str] = ()) -> None:
        """Check prospective paths before Git can refresh its index."""
        self._assert_native_fsmonitor()
        drivers = self._git_bytes(
            'config',
            '--name-only',
            '--get-regexp',
            r'^filter\..+\.(clean|process)$',
            allow_missing=True,
        )
        # A path-limited commit can still refresh files outside the write set.
        scope = () if drivers else (self._relative(self._MANAGED_DIRECTORY),)
        indexed = self._git_bytes('ls-files', '--cached', '-z', '--', *scope)
        committed = self._git_bytes(
            'ls-tree', '-r', '--name-only', '-z', 'HEAD', '--', *scope
        )
        all_paths = {os.fsencode(path) for path in paths}
        all_paths.update(indexed.split(b'\x00'))
        all_paths.update(committed.split(b'\x00'))
        all_paths.discard(b'')
        if all_paths:
            self._assert_native_filters(all_paths, drivers)

    def _assert_native_filters(self, paths: set[bytes], drivers: bytes) -> None:
        # Git uses the same output for unset attributes and equally named drivers.
        ambiguous = (b'filter.unset.', b'filter.unspecified.')
        if any(driver.startswith(ambiguous) for driver in drivers.splitlines()):
            fail(PersistenceConflictError, 'Git clean filters block native writes')
        requested = b'\x00'.join(paths) + b'\x00'
        for source in ((), ('--cached',), ('--source=HEAD',)):
            attributes = self._git_bytes(
                'check-attr', '-z', '--stdin', *source, 'filter', stdin=requested
            )
            filters = attributes.split(b'\x00')[2::3]
            if any(state not in {b'unspecified', b'unset'} for state in filters):
                fail(PersistenceConflictError, 'Git clean filters block native writes')

    def _assert_staged_projections(self, projections: Mapping[str, str]) -> None:
        for path, content in projections.items():
            if self._git_bytes('show', f':{path}') != content.encode('utf-8'):
                fail(PersistenceConflictError, 'staged projection content mismatch')

    def _restore_projections(
        self,
        written: Mapping[str, bytes],
        previous_pointer: bytes | None,
    ) -> None:
        for path, value in written.items():
            target = self._project_root / path
            self._assert_owned_path(target)
            if target.is_file() and target.read_bytes() == value:
                if target == self._project_root / self._CURRENT_PATH and (
                    previous_pointer is not None
                ):
                    self._replace_file(target, previous_pointer)
                else:
                    target.unlink()

    def _create_native_parents(self, target: Path, created: list[Path]) -> None:
        for parent in reversed(target.relative_to(self._project_root).parents[:-1]):
            directory = self._project_root / parent
            if not directory.exists():
                directory.mkdir()
                created.append(directory)

    def _restore_native(
        self,
        edits: Sequence[NativeArtifactEdit],
        written: Mapping[str, int | None],
        created_directories: Sequence[Path],
    ) -> None:
        for edit in edits:
            if edit.path not in written:
                continue
            target = self._native.target(edit.path)
            if read_native_target(target) != edit.after:
                continue
            if edit.before is None:
                target.unlink()
            else:
                self._replace_file(target, edit.before, mode=written[edit.path])
        for directory in reversed(created_directories):
            directory.rmdir()

    def _expected_projections(
        self,
        records: Sequence[ArtifactRecord],
    ) -> dict[str, str]:
        projections: dict[str, str] = {}
        for record in records:
            projection = {
                'artifact_id': record.artifact_id,
                'kind': record.kind,
                'project_id': record.project_id,
                'session_id': record.session_id,
                'revision': record.revision,
                'source_verification_set_revision': (
                    record.source_verification_set_revision
                ),
                'status': record.status,
                'payload': record.payload,
            }
            projections[self._record_projection_path(record)] = self._json_content(
                projection,
            )
        first = records[0]
        projections[self._relative(self._CURRENT_PATH)] = self._json_content(
            {
                'project_id': first.project_id,
                'session_id': first.session_id,
                'revision': first.revision,
                'source_verification_set_revision': (
                    first.source_verification_set_revision
                ),
                'artifacts': {
                    record.kind: self._record_projection_path(record)
                    for record in records
                },
            },
        )
        return projections

    @staticmethod
    def _json_content(value: Mapping[str, object]) -> str:
        return f'{json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True)}\n'

    def _write_projection(self, path: Path, value: bytes) -> None:
        self._assert_owned_path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._replace_file(
            path, value, create=path != self._project_root / self._CURRENT_PATH
        )

    @staticmethod
    def _replace_file(
        path: Path,
        value: bytes,
        *,
        mode: int | None = None,
        create: bool = False,
    ) -> None:
        with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
            replacement = Path(temporary.name)
            try:
                temporary.write(value)
                temporary.close()
                if mode is not None:
                    replacement.chmod(mode)
                if create:
                    path.hardlink_to(replacement)
                else:
                    replacement.replace(path)
            finally:
                replacement.unlink(missing_ok=True)

    def _assert_owned_path(self, path: Path) -> None:
        """Reject links within the managed subtree before touching a path."""
        current = path
        while current != self._project_root:
            if current.is_symlink():
                fail(PersistenceConflictError, 'managed workspace path is a symlink')
            current = current.parent

    def _record_projection_path(self, record: ArtifactRecord) -> str:
        return self._relative(
            self._MANAGED_DIRECTORY
            / 'revisions'
            / str(record.revision)
            / f'{record.kind}.json',
        )

    def _commit_parent(self, commit_id: str) -> str:
        parents = self._git('show', '--no-patch', '--format=%P', commit_id).split()
        if len(parents) != 1:
            fail(PersistenceConflictError, 'managed commit must have one parent')
        return parents[0]

    def _committed_paths(self, parent: str, commit_id: str) -> set[str]:
        paths = self._git_bytes(
            'diff',
            '--name-only',
            '--no-renames',
            '-z',
            parent,
            commit_id,
            '--',
        )
        return {
            path.decode('utf-8', errors='surrogateescape')
            for path in paths.split(b'\x00')
            if path
        }

    def _relative(self, path: Path) -> str:
        return path.as_posix()

    def _with_commit_metadata(
        self,
        records: Sequence[ArtifactRecord],
        commit_id: str | None,
        changed_paths: tuple[str, ...],
    ) -> tuple[ArtifactRecord, ...]:
        return tuple(
            replace(
                record,
                commit_id=commit_id,
                changed_paths=changed_paths,
            )
            for record in records
        )

    def _git(
        self,
        *arguments: str,
        exact: bool = False,
        allow_missing: bool = False,
        reflog_action: str | None = None,
    ) -> str:
        if arguments[0] in {'log', 'show', 'reflog'}:
            arguments = ('-c', 'log.showSignature=false', *arguments)
        output = self._git_bytes(
            *arguments,
            allow_missing=allow_missing,
            reflog_action=reflog_action,
        ).decode('utf-8')
        return output if exact else output.rstrip('\r\n')

    def _git_bytes(
        self,
        *arguments: str,
        allow_missing: bool = False,
        reflog_action: str | None = None,
        stdin: bytes | None = None,
    ) -> bytes:
        environment = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith('GIT_')
        }
        environment['GIT_OPTIONAL_LOCKS'] = '0'
        command = ['git', '-C', str(self._project_root)]
        if arguments[0] != 'check-ignore':
            command.append('--literal-pathspecs')
        if reflog_action is not None:
            environment['GIT_REFLOG_ACTION'] = reflog_action
            command.extend(('-c', 'core.logAllRefUpdates=true'))
        command.extend(arguments)
        try:
            result = subprocess.run(  # noqa: S603
                command,
                input=stdin,
                check=True,
                capture_output=True,
                env=environment,
            )
        except subprocess.CalledProcessError as error:
            if allow_missing and error.returncode == 1:
                return b''
            message = error.stderr.decode('utf-8', errors='replace').strip()
            fail(RuntimeError, f'Git workspace operation failed: {message}')
        except OSError as error:
            fail(RuntimeError, f'Git workspace operation failed: {error}')
        return result.stdout


def _overlaps_path(path: Path, reserved: Path) -> bool:
    return path.is_relative_to(reserved) or reserved.is_relative_to(path)
