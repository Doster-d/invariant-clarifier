"""Commit local snapshots atomically or coordinate an exact workspace retry."""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path

from reqstool_python_decorators.decorators.decorators import Requirements

from invariant_clarification import ClarificationSession, duplicate_removal_session
from invariant_clarification.domain.errors import (
    PersistenceConflictError,
    ProjectStateError,
    RevisionConflictError,
    StoredStateError,
    WorkspaceReconciliationError,
    fail,
)
from invariant_clarification.persistence import (
    _artifact_records,
    _native_snapshot,
    schema,
    sqlite,
)
from invariant_clarification.persistence.workspace._publication import (
    WorkspacePublication,
)
from invariant_clarification.service import _native_proof, _verification
from invariant_clarification.service._project import DEMO_TRACEABILITY, Project
from invariant_clarification.service.artifacts import (
    NativeArtifactEdit,
    SQLiteArtifactRepository,
    TransactionalArtifactRepository,
    WorkspaceArtifactRepository,
    WorkspaceWriteRejectedError,
)

type ProjectRepository = TransactionalArtifactRepository | WorkspaceArtifactRepository


def _revision(project: Project) -> _artifact_records.RevisionWrite:
    artifacts = project.managed_payloads()
    identifiers = {entry['artifact_id'] for entry in artifacts.values()}
    if len(identifiers) != len(artifacts):
        fail(ValueError, 'artifact identifiers must be unique')
    return _artifact_records.RevisionWrite(
        project_id=project.session.project_id,
        session_id=project.session.session_id,
        revision=project.session.revision,
        expected_revision=project.records[0].revision if project.records else 0,
        source_verification_set_revision=project.verification.revision,
        artifacts=artifacts,
    )


@dataclass(frozen=True, slots=True)
class _Workspace:
    repository: WorkspaceArtifactRepository
    journal: sqlite.WorkspaceWriteJournal

    def reserve(
        self,
        project: Project,
        snapshot: dict[str, object],
        revision: _artifact_records.RevisionWrite,
    ) -> WorkspacePublication:
        session_id = project.session.session_id
        if not self.journal.is_current(session_id, project.session.revision - 1):
            fail(
                RevisionConflictError, 'workspace operation starts at a stale revision'
            )
        baseline = self._baseline(project, revision['expected_revision'])
        pending = self.journal.begin(
            project.session,
            snapshot,
            source_revision=project.session.revision - 1,
            base=baseline,
        )
        native = project.preparation
        if (
            isinstance(native, _native_proof.NativeProof)
            and pending.base_commit != native.base_commit
        ):
            fail(
                PersistenceConflictError, 'native preparation differs from pending base'
            )
        claim = None
        if pending.operation_id is not None:
            claim = partial(
                self.journal.start_publication, session_id, pending.operation_id
            )
        return WorkspacePublication(
            pending,
            claim,
            partial(self.journal.bind_commit, session_id, pending.operation_id),
        )

    def publish(
        self,
        project: Project,
        snapshot: dict[str, object],
        revision: _artifact_records.RevisionWrite,
        edits: Sequence[NativeArtifactEdit] | None,
    ) -> Project:
        publication = self.reserve(project, snapshot, revision)
        pending = publication.intent
        revision['expected_revision'] = pending.expected_managed_revision
        try:
            records = self.repository.apply_revision(
                **revision, publication=publication, native_edits=edits
            )
        except (OSError, RuntimeError) as error:
            rolled_back = isinstance(error, WorkspaceWriteRejectedError)
            if publication.needs_reconciliation and not rolled_back:
                message = 'verify the pending workspace publication before retrying'
                raise WorkspaceReconciliationError(message) from error
            # Never release a claimed write unless the adapter proved rollback.
            if pending.operation_id is not None:
                self.journal.cancel(
                    project.session.session_id,
                    pending.operation_id,
                    unstarted_only=not rolled_back,
                )
            raise
        return self._verified_publication(project, records)

    def _verified_publication(
        self, project: Project, records: tuple[_artifact_records.ArtifactRecord, ...]
    ) -> Project:
        if not records or not records[0].commit_id:
            fail(WorkspaceReconciliationError, 'missing workspace publication commit')
        committed = replace(project, commit=records[0].commit_id)
        published = committed.bind(records, workspace=True)
        if published.authorization is None:
            fail(WorkspaceReconciliationError, 'inconsistent workspace publication')
        return published

    def _baseline(self, project: Project, expected: int) -> tuple[int, str] | None:
        if self.journal.is_pending(project.session.session_id):
            return None
        native = project.preparation
        base = self.repository.workspace_head(
            native=isinstance(native, _native_proof.NativeProof)
        )
        if isinstance(native, _native_proof.NativeProof) and native.base_commit != base:
            fail(
                PersistenceConflictError,
                'native preparation has a stale workspace base',
            )
        if project.commit is not None:
            records = self.repository.load_latest(
                project_id=project.session.project_id,
                session_id=project.session.session_id,
            )
            if records[0].commit_id != project.commit:
                fail(
                    PersistenceConflictError, 'prior workspace commit no longer matches'
                )
            expected = records[0].revision
        return expected, base


def _repository(
    database: schema.SQLiteDatabase,
    repository: ProjectRepository | None,
    root: str | Path | None,
) -> ProjectRepository:
    if root is not None:
        return WorkspaceArtifactRepository(root, sqlite_database=database)
    if repository is None:
        return SQLiteArtifactRepository(database)
    if isinstance(repository, WorkspaceArtifactRepository):
        return repository
    if not isinstance(repository, TransactionalArtifactRepository):
        fail(TypeError, 'local artifacts must join the session transaction')
    if repository.database_path != database.path:
        fail(ValueError, 'local artifacts must share the session database')
    return repository


class Publication:
    """Select a persistence boundary once, before the first project is opened."""

    def __init__(
        self,
        database: Path,
        repository: ProjectRepository | None,
        root: str | Path | None,
    ) -> None:
        """Keep all local SQLite writes within the session's database transaction."""
        if root is not None and repository is not None:
            fail(ValueError, 'choose artifact repository or project root')
        self._store = sqlite.SessionStore(database)
        self._repository = _repository(self._store.database, repository, root)
        self._journal = sqlite.WorkspaceWriteJournal(self._store.database)

    @property
    def uses_workspace(self) -> bool:
        """Return whether publication must bind a Git commit."""
        return isinstance(self._repository, WorkspaceArtifactRepository)

    def pending(self, project: Project) -> bool:
        """A project with a reserved commit can retry only that operation."""
        return self._journal.is_pending(project.session.session_id)

    def open(self, project_id: str, session_id: str) -> Project:
        """Initialize a new session or restore a matching persisted session."""
        project = _load_or_initialize_project(self._store, project_id, session_id)
        return self.restore(project)

    def restore(self, project: Project, *, refresh: bool = False) -> Project:
        """Never reuse an authorization after a durable change by another client."""
        if not self._journal.is_current(
            project.session.session_id, project.session.revision
        ):
            return replace(
                project, authorization=None, records=(), binding_error='stale_session'
            )
        if refresh and (not self.uses_workspace or project.authorization is None):
            return project
        if project.preparation is _native_proof.Preparation.AWAITING or self.pending(
            project
        ):
            return replace(project, authorization=None, evidence=None, records=())
        try:
            records = self._repository.load_latest(
                project_id=project.session.project_id,
                session_id=project.session.session_id,
            )
        except KeyError:
            records = ()
        return project.bind(records, workspace=self.uses_workspace)

    @Requirements('invariant-clarification:CORE_APP_0003.3')
    def save(
        self, project: Project, edits: Sequence[NativeArtifactEdit] | None = None
    ) -> Project:
        """Expose managed records only when the matching snapshot is durable."""
        if not self.uses_workspace and (
            project.commit is not None or self.pending(project)
        ):
            fail(
                PersistenceConflictError, 'workspace binding requires the project root'
            )
        snapshot = project.snapshot()
        expected = project.session.revision - 1
        if project.authorization is None:
            if project.commit is not None:
                snapshot['workspace_commit_id'] = project.commit
            self._store.save_snapshot(
                project.session, snapshot, expected_revision=expected
            )
            return project
        revision = _revision(project)
        if not isinstance(self._repository, WorkspaceArtifactRepository):
            with sqlite.saving_snapshot(
                self._store.database,
                project.session,
                snapshot,
                expected_revision=expected,
            ) as connection:
                published = project.bind(
                    self._repository.apply_in_transaction(connection, **revision),
                    workspace=False,
                )
                if published.authorization is None:
                    fail(PersistenceConflictError, 'invalid local artifact publication')
            return published
        published = _Workspace(self._repository, self._journal).publish(
            project, snapshot, revision, edits
        )
        self._store.save_snapshot(
            project.session,
            snapshot,
            workspace_commit_id=published.commit,
            expected_revision=expected,
        )
        return published


def _load_or_initialize_project(
    store: sqlite.SessionStore, project_id: str, session_id: str
) -> Project:
    """Create missing demo state or reopen a coherent pair of stored revisions."""
    try:
        session, snapshot = store.load_project(session_id)
    except KeyError:
        session, _ = duplicate_removal_session(
            project_id=project_id, session_id=session_id
        )
        return _initialize(store, session)
    if session.project_id != project_id:
        fail(ProjectStateError, 'project does not match stored session')
    if snapshot is None:
        return _demo_project(session)
    if (
        snapshot.get('revision') == session.revision
        or _native_snapshot.NATIVE in snapshot
    ):
        try:
            return Project.restore(session, snapshot)
        except (KeyError, TypeError, ValueError) as error:
            message = 'invalid stored verification data'
            raise StoredStateError(message) from error
    return _initialize(store, session)


def _demo_project(session: ClarificationSession) -> Project:
    return Project(
        session, _verification.build_verification(session, DEMO_TRACEABILITY)
    )


def _initialize(store: sqlite.SessionStore, session: ClarificationSession) -> Project:
    project = _demo_project(session)
    store.save_snapshot(session, project.snapshot())
    return project
