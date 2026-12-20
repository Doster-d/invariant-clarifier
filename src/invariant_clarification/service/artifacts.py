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

_ALLOWED_KINDS = (
    'requirement',
    'verification',
    'change',
    'decision',
    'authorization',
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

    _MANAGED_DIRECTORY = Path('.invariant-clarification') / 'artifacts'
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
    ) -> tuple[ArtifactRecord, ...]:
        """Apply one revision, commit its projections, and return commit metadata."""
        requested = SQLiteArtifactRepository._records(  # noqa: SLF001
            project_id=project_id,
            session_id=session_id,
            revision=revision,
            source_verification_set_revision=source_verification_set_revision,
            artifacts=artifacts,
        )
        head = self._assert_clean_workspace()
        action = self._reflog_action(recovery)
        latest = self._load_latest_or_none(project_id, session_id)
        projections = self._expected_projections(requested)
        for path in projections:
            self._assert_owned_path(self._project_root / path)
        pointer = self._project_root / self._CURRENT_PATH
        requested_pointer = projections[self._relative(self._CURRENT_PATH)]
        if pointer.is_file() and pointer.read_bytes() == requested_pointer.encode(
            'utf-8'
        ):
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

    def workspace_head(self) -> str:
        """Return the base commit if the managed workspace is clean."""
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

    def _status_paths(self) -> set[str]:
        output = self._git(
            'status',
            '--porcelain=v1',
            '--untracked-files=all',
            '--',
            self._relative(self._MANAGED_DIRECTORY),
        )
        paths: set[str] = set()
        for line in output.splitlines():
            if not line:
                continue
            path = line[3:]
            if ' -> ' in path:
                path = path.split(' -> ', 1)[1]
            paths.add(path)
        return paths

    def _commit_metadata(  # noqa: C901
        self,
        records: Sequence[ArtifactRecord],
    ) -> tuple[str, tuple[str, ...]]:
        self._assert_worktree_root()
        projections = self._expected_projections(records)
        paths = tuple(sorted(projections))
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
        if not commit_id or self._committed_paths(commit_id) != set(paths):
            fail(PersistenceConflictError, 'managed projection commit missing')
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
        return commit_id, paths

    def _commit_projections(
        self,
        head: str,
        revision: int,
        projections: Mapping[str, str],
        *,
        action: str | None,
        start_publication: Callable[[], None] | None,
    ) -> None:
        paths = tuple(sorted(projections))
        previous_pointer = self._preflight_write(head, paths)
        if start_publication is not None:
            start_publication()
        staged = False
        written: dict[str, bytes] = {}
        try:
            for path, content in projections.items():
                value = content.encode('utf-8')
                self._write_projection(self._project_root / path, value)
                written[path] = value
            if self._git_head() != head or self._status_paths() != set(paths):
                fail(PersistenceConflictError, 'managed workspace changed unexpectedly')
            self._git('add', '--', *paths)
            staged = True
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
            if not self._rollback_projections(
                head,
                paths,
                written,
                previous_pointer,
                staged=staged,
            ):
                raise
            raise WorkspaceWriteRejectedError(str(error)) from error

    def _rollback_projections(
        self,
        head: str,
        paths: tuple[str, ...],
        written: Mapping[str, bytes],
        previous_pointer: bytes | None,
        *,
        staged: bool,
    ) -> bool:
        if self._git_head() != head:
            return False
        self._restore_projections(written, previous_pointer)
        if staged:
            self._git('restore', '--staged', '--source', head, '--', *paths)
        return not self._status_paths()

    def _preflight_write(self, head: str, paths: tuple[str, ...]) -> bytes | None:
        if self._git('check-ignore', '--', *paths, allow_missing=True):
            fail(
                WorkspaceWriteRejectedError, 'managed projection destination is ignored'
            )
        pointer = self._relative(self._CURRENT_PATH)
        for path in paths:
            if path != pointer and (self._project_root / path).exists():
                fail(
                    WorkspaceWriteRejectedError, 'immutable artifact projection exists'
                )
        if self._git_head() != head:
            fail(
                PersistenceConflictError, 'workspace HEAD changed during artifact apply'
            )
        previous = self._project_root / pointer
        return previous.read_bytes() if previous.is_file() else None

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
                    self._replace_pointer(target, previous_pointer)
                else:
                    target.unlink()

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
        if path == self._project_root / self._CURRENT_PATH:
            self._replace_pointer(path, value)
        else:
            with path.open('xb') as projection:
                projection.write(value)

    @staticmethod
    def _replace_pointer(path: Path, value: bytes) -> None:
        with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
            replacement = Path(temporary.name)
            try:
                temporary.write(value)
                temporary.close()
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

    def _committed_paths(self, commit_id: str) -> set[str]:
        parents = self._git('show', '--no-patch', '--format=%P', commit_id).split()
        if len(parents) != 1:
            fail(PersistenceConflictError, 'managed commit must have one parent')
        paths = self._git(
            'diff',
            '--name-only',
            '--no-renames',
            parents[0],
            commit_id,
            '--',
        )
        return set(paths.splitlines())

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
        environment = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith('GIT_')
        }
        if reflog_action is not None:
            environment['GIT_REFLOG_ACTION'] = reflog_action
            arguments = ('-c', 'core.logAllRefUpdates=true', *arguments)
        try:
            result = subprocess.run(  # noqa: S603
                ['git', '-C', str(self._project_root), *arguments],  # noqa: S607
                check=True,
                capture_output=True,
                env=environment,
            )
        except subprocess.CalledProcessError as error:
            if allow_missing and error.returncode == 1:
                return ''
            message = error.stderr.decode('utf-8', errors='replace').strip()
            fail(RuntimeError, f'Git workspace operation failed: {message}')
        except OSError as error:
            fail(RuntimeError, f'Git workspace operation failed: {error}')
        output = result.stdout.decode('utf-8')
        return output if exact else output.rstrip('\r\n')
