"""Persist managed revisions and their verified Git workspace projections."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from contextlib import ExitStack
from dataclasses import dataclass, field, replace
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Protocol, Unpack, runtime_checkable

from reqstool_python_decorators.decorators.decorators import Requirements
from sqlalchemy.engine import Connection

from invariant_clarification.domain.errors import PersistenceConflictError, fail
from invariant_clarification.domain.frozen import mutable_json
from invariant_clarification.persistence._artifact_records import (
    ArtifactRecord,
    RevisionWrite,
    records_from_revision,
)
from invariant_clarification.persistence._artifact_store import (
    SQLiteArtifactRepository,
    assert_new_revision,
)
from invariant_clarification.persistence._native_snapshot import NATIVE_FILES
from invariant_clarification.persistence.schema import SQLiteDatabase
from invariant_clarification.persistence.workspace._git import (
    GitWorkspaceTimeoutError,
    WorkspaceGit,
)
from invariant_clarification.persistence.workspace._git_policy import NativeGitPolicy
from invariant_clarification.persistence.workspace._native_artifacts import (
    PROJECTION_DIRECTORY,
    NativeArtifactEdit,
    NativeFileDigests,
    NativeFileWrite,
    NativeWorkspace,
    native_file_metadata,
    read_native_file_metadata,
)
from invariant_clarification.persistence.workspace._projections import (
    POINTER_PATH,
    ManagedProjections,
    ProjectionCommit,
    expected_projections,
)
from invariant_clarification.persistence.workspace._publication import (
    WorkspacePublication,
    WorkspaceWriteRejectedError,
)

_NATIVE_FORMAT_KEY = 'native_files_format'
_NATIVE_FORMAT = 'sha256-v1'
_NATIVE_RECHECK_FAILURE = 'native baseline could not be verified before writing'
_SQLITE_SUFFIXES = ('', '-journal', '-shm', '-wal')
_MANAGED_PATHS = (PROJECTION_DIRECTORY.as_posix(),)


@runtime_checkable
class ArtifactRepository(Protocol):
    """Store managed project artifact revisions behind an adapter."""

    def apply_revision(  # noqa: PLR0913, WPS211 - adapter keyword contract
        self,
        *,
        project_id: str,
        session_id: str,
        revision: int,
        expected_revision: int,
        source_verification_set_revision: int,
        artifacts: Mapping[str, Mapping[str, object]],
    ) -> tuple[ArtifactRecord, ...]:
        """Return a nonempty tuple of stored records.

        A new revision must advance from ``expected_revision``. An identical
        retry of the current revision returns its records even if the original
        expectation is no longer current. Raise ``PersistenceConflictError`` for
        historical writes, a mismatch on replay, or an unexpected baseline.
        """

    def load_latest(
        self,
        *,
        project_id: str,
        session_id: str,
    ) -> tuple[ArtifactRecord, ...]:
        """Return the latest records or raise ``KeyError`` if none exist."""


@runtime_checkable
class TransactionalArtifactRepository(Protocol):
    """Store managed project artifacts within the caller's database transaction."""

    @property
    def database_path(self) -> Path:
        """Return the database that owns the artifact revisions."""

    def apply_in_transaction(
        self, connection: Connection, **fields: Unpack[RevisionWrite]
    ) -> tuple[ArtifactRecord, ...]:
        """Return nonempty stored records within the caller's write transaction."""

    def load_latest(
        self, *, project_id: str, session_id: str
    ) -> tuple[ArtifactRecord, ...]:
        """Return the latest records or raise ``KeyError`` if none exist."""


@dataclass(frozen=True, slots=True)
class _WorkspaceWrite:
    head: str
    projections: Mapping[str, bytes]
    edits: Sequence[NativeArtifactEdit]

    @property
    def native_paths(self) -> tuple[str, ...]:
        return tuple(edit.path for edit in self.edits)

    @property
    def policy_paths(self) -> tuple[str, ...]:
        return (*self.projections, *self.native_paths)

    @property
    def paths(self) -> tuple[str, ...]:
        native_changes = (edit.path for edit in self.edits if edit.before != edit.after)
        return tuple(sorted((*self.projections, *native_changes)))


@dataclass(slots=True)
class _WorkspaceRollback:
    previous_pointer: bytes | None
    native: NativeFileWrite | None
    projections: dict[str, bytes] = field(default_factory=dict)
    staging_started: bool = False
    commit_started: bool = False


class WorkspaceArtifactRepository:  # noqa: WPS214 - single publication owner
    """Own workspace publication and replay before storing the verified revision."""

    def __init__(
        self,
        project_root: str | Path,
        sqlite_repository: ArtifactRepository | None = None,
        *,
        sqlite_path: str | Path | None = None,
        sqlite_database: SQLiteDatabase | None = None,
    ) -> None:
        """Use one store option; generic adapters support only projection-only writes.

        Native edits require an owned SQLite store or an injected
        ``SQLiteArtifactRepository``.
        """
        if sqlite_repository is not None and sqlite_path is not None:
            fail(ValueError, 'choose sqlite repository or sqlite path')
        if sqlite_database is not None and (
            sqlite_repository is not None or sqlite_path is not None
        ):
            fail(
                ValueError, 'choose sqlite database, sqlite path, or sqlite repository'
            )
        if sqlite_repository is not None and not isinstance(
            sqlite_repository, ArtifactRepository
        ):
            fail(TypeError, 'sqlite_repository must implement ArtifactRepository')
        self._project_root = Path(project_root).resolve()
        self._owned_store: SQLiteArtifactRepository | None = None
        if sqlite_repository is None:
            database: SQLiteDatabase | str | Path | None = sqlite_database
            if database is None:
                database = sqlite_path or self._project_root / 'invariant.sqlite3'
            self._owned_store = SQLiteArtifactRepository(database)
            self._repository: ArtifactRepository = self._owned_store
        else:
            self._repository = sqlite_repository
        self._git = WorkspaceGit(self._project_root)
        self._projections = ManagedProjections(
            self._project_root, self._git.text, self._git.run, _replace_file
        )
        self._native = NativeWorkspace(self._project_root, self._git.run)
        self._git_policy = NativeGitPolicy(
            self._project_root,
            PROJECTION_DIRECTORY.as_posix(),
            self._git.text,
            self._git.run,
        )

    @Requirements('invariant-clarification:CORE_APP_0003')
    def apply_revision(  # noqa: PLR0913, WPS210, WPS211 - ordered publication phases
        self,
        *,
        project_id: str,
        session_id: str,
        revision: int,
        expected_revision: int,
        source_verification_set_revision: int,
        artifacts: Mapping[str, Mapping[str, object]],
        publication: WorkspacePublication | None = None,
        native_edits: Sequence[NativeArtifactEdit] | None = None,
    ) -> tuple[ArtifactRecord, ...]:
        """Return nonempty stored records and metadata for their verified Git commit.

        Advance from the expected revision or replay the identical current revision.
        An exact retry can also reconcile a verified Git commit not yet stored.
        Native writes need a bound intent and a SQLite store for the prepared records.
        """
        edits = () if native_edits is None else tuple(native_edits)
        metadata = (
            None
            if native_edits is None
            else self._native_metadata(edits, expected_revision, publication)
        )
        prepared_store = (
            self._owned_store if metadata is None else self._native_store(metadata)
        )
        artifacts = _with_native_metadata(artifacts, metadata)
        requested = records_from_revision(
            project_id=project_id,
            session_id=session_id,
            revision=revision,
            source_verification_set_revision=source_verification_set_revision,
            artifacts=artifacts,
        )
        if prepared_store is None:
            artifacts = self._standalone_inputs(requested, artifacts)
        projections = expected_projections(requested)
        write = _WorkspaceWrite(
            self._publication_head(projections, metadata), projections, edits
        )
        commit = self._publish_revision(
            write, requested[0], expected_revision, metadata, publication
        )
        stored = (
            self._store_injected_revision(requested, expected_revision, artifacts)
            if prepared_store is None
            else prepared_store.apply_prepared_revision(
                requested, expected_revision=expected_revision
            )
        )
        return _with_commit_metadata(stored, commit)

    def workspace_head(self, *, native: bool = False) -> str:
        """Return the base commit if the managed workspace is clean."""
        if native:
            self._git_policy.assert_status_safe()
        return self._assert_clean_workspace()

    @Requirements('invariant-clarification:CORE_APP_0003')
    def load_latest(
        self,
        *,
        project_id: str,
        session_id: str,
    ) -> tuple[ArtifactRecord, ...]:
        """Attach verified commit metadata, or propagate ``KeyError`` if absent."""
        records = self._repository.load_latest(
            project_id=project_id,
            session_id=session_id,
        )
        return _with_commit_metadata(records, self._stored_commit(records))

    def _publish_revision(
        self,
        write: _WorkspaceWrite,
        request: ArtifactRecord,
        expected_revision: int,
        metadata: Mapping[str, NativeFileDigests] | None,
        publication: WorkspacePublication | None,
    ) -> ProjectionCommit:
        # Only publication can interpret the adapter's missing revision as a
        # candidate initial baseline. A mismatching Git pointer still fails.
        try:
            latest = self._repository.load_latest(
                project_id=request.project_id,
                session_id=request.session_id,
            )
        except KeyError:
            latest = None
        pointer = self._project_root / POINTER_PATH
        requested_pointer = write.projections[POINTER_PATH]
        if pointer.is_file() and pointer.read_bytes() == requested_pointer:
            _assert_replay_revision(
                request, latest, expected_revision, publication, metadata
            )
        else:
            self._assert_previous_revision(
                latest, pointer, request.revision, expected_revision
            )
            if publication is not None:
                publication.assert_base(write.head)
            self._publish_workspace_files(write, request.revision, publication)
        commit = self._verify_workspace_commit(write.projections, metadata)
        if publication is not None:
            publication.bind_verified(
                commit.commit_id,
                commit.parent,
                self._git.reflog_witnesses,
            )
        return commit

    def _store_injected_revision(
        self,
        requested: tuple[ArtifactRecord, ...],
        expected_revision: int,
        artifacts: Mapping[str, Mapping[str, object]],
    ) -> tuple[ArtifactRecord, ...]:
        first = requested[0]
        return self._repository.apply_revision(
            project_id=first.project_id,
            session_id=first.session_id,
            revision=first.revision,
            expected_revision=expected_revision,
            source_verification_set_revision=first.source_verification_set_revision,
            artifacts=artifacts,
        )

    def _standalone_inputs(
        self,
        records: Sequence[ArtifactRecord],
        artifacts: Mapping[str, Mapping[str, object]],
    ) -> dict[str, dict[str, object]]:
        # Snapshot before claim or Git can run; storage must match the commit.
        use_frozen_payload = isinstance(self._repository, SQLiteArtifactRepository)
        return {
            record.kind: {
                **artifacts[record.kind],
                'payload': (
                    record.payload
                    if use_frozen_payload
                    else mutable_json(record.payload)
                ),
            }
            for record in records
        }

    def _publication_head(
        self,
        projections: Mapping[str, bytes],
        native: Mapping[str, NativeFileDigests] | None,
    ) -> str:
        if native is not None:
            self._git_policy.assert_status_safe((*projections, *native))
        head = self._assert_clean_workspace()
        for path in projections:
            self._projections.assert_owned(path)
        return head

    def _assert_previous_revision(
        self,
        latest: Sequence[ArtifactRecord] | None,
        pointer: Path,
        revision: int,
        expected_revision: int,
    ) -> None:
        if latest is not None:
            self._stored_commit(latest)
        elif pointer.exists():
            fail(PersistenceConflictError, 'managed workspace pointer is divergent')
        assert_new_revision(
            current_revision=0 if latest is None else latest[0].revision,
            expected_revision=expected_revision,
            revision=revision,
        )

    def _native_metadata(
        self,
        edits: Sequence[NativeArtifactEdit],
        expected_revision: int,
        publication: WorkspacePublication | None,
    ) -> dict[str, NativeFileDigests]:
        if (
            publication is None
            or not publication.intent.operation_id
            or publication.intent.expected_managed_revision != expected_revision
            or publication.claim is None
        ):
            fail(PersistenceConflictError, 'native edit requires a bound write intent')
        metadata = native_file_metadata(edits)
        if publication.intent.native_files != metadata:
            fail(PersistenceConflictError, 'native edits differ from durable journal')
        return metadata

    def _native_store(
        self,
        metadata: Mapping[str, NativeFileDigests],
    ) -> SQLiteArtifactRepository:
        repository = self._repository
        if not isinstance(repository, SQLiteArtifactRepository):
            fail(PersistenceConflictError, 'native edit requires SQLite state')
        database = repository.database_path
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
        return repository

    def _assert_clean_workspace(self) -> str:
        head = self._git.head()
        if self._git.status_paths(_MANAGED_PATHS):
            fail(PersistenceConflictError, 'managed workspace has pre-existing changes')
        return head

    def _stored_commit(self, records: Sequence[ArtifactRecord]) -> ProjectionCommit:
        return self._verify_workspace_commit(
            expected_projections(records),
            _stored_native_metadata(records),
        )

    def _verify_workspace_commit(
        self,
        projections: Mapping[str, bytes],
        native: Mapping[str, NativeFileDigests] | None,
    ) -> ProjectionCommit:
        self._git.assert_worktree_root()
        if native:
            self._git_policy.assert_status_safe((*projections, *native))
        if self._git.status_paths(_MANAGED_PATHS):
            fail(PersistenceConflictError, 'managed workspace has pre-existing changes')
        native_changes = (
            path
            for path, digests in (native or {}).items()
            if digests['before_sha256'] != digests['after_sha256']
        )
        commit = self._projections.verify_commit(projections, native_changes)
        if native:
            self._native.assert_commit(commit.commit_id, commit.parent, native)
            self._assert_clean_native(tuple(native))
        return commit

    def _publish_workspace_files(
        self,
        write: _WorkspaceWrite,
        revision: int,
        publication: WorkspacePublication | None,
    ) -> None:
        rollback = _WorkspaceRollback(
            self._preflight_write(write),
            (
                NativeFileWrite(self._project_root, _replace_file)
                if write.edits
                else None
            ),
        )
        self._claim_publication(publication, write.edits)
        try:
            self._write_and_commit(write, rollback, revision, publication)
        except (OSError, RuntimeError) as error:
            if not self._rollback_workspace(write, rollback, error):
                raise
            raise _rejected_write(error, journaled=publication is not None) from error

    def _claim_publication(
        self,
        publication: WorkspacePublication | None,
        edits: Sequence[NativeArtifactEdit],
    ) -> None:
        if publication is None or publication.claim is None:
            return
        publication.start()
        try:
            self._native.assert_worktree_baselines(edits)
        except (OSError, PersistenceConflictError) as error:
            # Only this call's successful claim is known not to have changed files.
            raise WorkspaceWriteRejectedError(_NATIVE_RECHECK_FAILURE) from error

    def _write_and_commit(
        self,
        write: _WorkspaceWrite,
        rollback: _WorkspaceRollback,
        revision: int,
        publication: WorkspacePublication | None,
    ) -> None:
        for path, encoded in write.projections.items():
            self._projections.write(path, encoded)
            rollback.projections[path] = encoded
        if rollback.native is not None:
            rollback.native.apply(write.edits)
            self._git_policy.assert_write_safe(write.policy_paths)
        if (
            self._git.head() != write.head
            or self._git.status_paths(_MANAGED_PATHS) != write.projections.keys()
        ):
            fail(PersistenceConflictError, 'managed workspace changed unexpectedly')
        paths = write.paths
        rollback.staging_started = True
        self._git.text('add', '--', *paths)
        if write.edits:
            self._native.assert_staged(write.edits)
            self._projections.assert_staged(write.projections)
        rollback.commit_started = True
        self._git.text(
            'commit',
            '--quiet',
            '-m',
            f'chore: apply artifact revision {revision}',
            '--',
            *paths,
            reflog_action=publication.reflog_action if publication else None,
        )

    def _rollback_workspace(
        self,
        write: _WorkspaceWrite,
        rollback: _WorkspaceRollback,
        error: OSError | RuntimeError,
    ) -> bool:
        # A commit timeout is ambiguous even if HEAD still appears unchanged.
        if rollback.commit_started and isinstance(error, GitWorkspaceTimeoutError):
            return False
        if self._git.head() != write.head:
            return False
        self._projections.restore(rollback.projections, rollback.previous_pointer)
        if rollback.native is not None:
            rollback.native.restore()
            self._git_policy.assert_status_safe(write.policy_paths)
        if rollback.staging_started:
            self._git.restore_index(write.head, write.paths)
        self._native.assert_baselines(write.head, write.edits)
        return not self._git.status_paths(_MANAGED_PATHS) and (
            not write.edits or not self._git.status_paths(write.native_paths)
        )

    def _assert_clean_native(self, paths: Sequence[str]) -> None:
        if self._git.status_paths(paths):
            fail(PersistenceConflictError, 'native workspace has pre-existing changes')

    def _preflight_write(
        self,
        write: _WorkspaceWrite,
    ) -> bytes | None:
        if write.edits:
            self._git_policy.assert_write_safe(write.policy_paths)
            self._native.assert_baselines(write.head, write.edits)
            self._assert_clean_native(write.native_paths)
        # check-ignore accepts pathnames, not Git's literal pathspec magic.
        # A leading ./ also keeps a pathname starting with ':' literal.
        destinations = tuple(f'./{path}' for path in write.policy_paths)
        if self._git.text('check-ignore', '--', *destinations, allow_missing=True):
            fail(PersistenceConflictError, 'workspace write destination is ignored')
        for path in write.projections:
            if path != POINTER_PATH and (self._project_root / path).exists():
                fail(PersistenceConflictError, 'immutable artifact projection exists')
        if self._git.head() != write.head:
            fail(
                PersistenceConflictError, 'workspace HEAD changed during artifact apply'
            )
        previous = self._project_root / POINTER_PATH
        return previous.read_bytes() if previous.is_file() else None


def _rejected_write(
    error: OSError | RuntimeError, *, journaled: bool
) -> PersistenceConflictError:
    message = (
        'workspace file operation failed' if isinstance(error, OSError) else str(error)
    )
    if journaled:
        return WorkspaceWriteRejectedError(message)
    return PersistenceConflictError(message)


def _with_commit_metadata(
    records: Sequence[ArtifactRecord],
    commit: ProjectionCommit,
) -> tuple[ArtifactRecord, ...]:
    return tuple(
        replace(record, commit_id=commit.commit_id, changed_paths=commit.paths)
        for record in records
    )


def _assert_replay_revision(
    request: ArtifactRecord,
    latest: Sequence[ArtifactRecord] | None,
    expected_revision: int,
    publication: WorkspacePublication | None,
    metadata: Mapping[str, NativeFileDigests] | None,
) -> None:
    if metadata is not None and (
        publication is None or publication.intent.publication_started is not True
    ):
        fail(PersistenceConflictError, 'native publication was not recorded')
    current_revision = 0 if latest is None else latest[0].revision
    if request.revision != current_revision:
        # Git can be ahead of storage after a failed write, but not behind it.
        assert_new_revision(
            current_revision=current_revision,
            expected_revision=expected_revision,
            revision=request.revision,
        )


def _with_native_metadata(
    artifacts: Mapping[str, Mapping[str, object]],
    metadata: Mapping[str, NativeFileDigests] | None,
) -> Mapping[str, Mapping[str, object]]:
    change = artifacts.get('change', {})
    payload = change.get('payload') if isinstance(change, Mapping) else None
    if metadata is None:
        if isinstance(payload, Mapping) and _NATIVE_FORMAT_KEY in payload:
            fail(PersistenceConflictError, 'native metadata requires explicit edits')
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


def _stored_native_metadata(
    records: Sequence[ArtifactRecord],
) -> dict[str, NativeFileDigests]:
    for record in records:
        if record.kind == 'change' and _NATIVE_FORMAT_KEY in record.payload:
            if record.payload[_NATIVE_FORMAT_KEY] != _NATIVE_FORMAT:
                fail(PersistenceConflictError, 'invalid native metadata format')
            return read_native_file_metadata(record.payload.get(NATIVE_FILES))
    return {}


def _replace_file(
    path: Path,
    encoded: bytes,
    *,
    mode: int | None = None,
    create: bool = False,
) -> None:
    with ExitStack() as cleanup:
        with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
            replacement = Path(temporary.name)
            cleanup.callback(replacement.unlink, missing_ok=True)
            temporary.write(encoded)
        if mode is not None:
            replacement.chmod(mode)
        if create:
            path.hardlink_to(replacement)
        else:
            replacement.replace(path)


def _overlaps_path(path: Path, reserved: Path) -> bool:
    return path.is_relative_to(reserved) or reserved.is_relative_to(path)
