"""One local project: validate transitions, persist them, then expose the result."""

from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from threading import RLock

from pydantic import StrictInt
from reqstool_python_decorators.decorators.decorators import Requirements

from invariant_clarification import (
    CandidateStatus,
    ClarificationAnswer,
    ClarificationSession,
    GeneratedVerificationSet,
    OracleCandidate,
    demo,
    reqstool_binding,
)
from invariant_clarification.domain.errors import (
    PersistenceConflictError,
    ProjectStateError,
    RevisionConflictError,
    fail,
)
from invariant_clarification.native_preparation.receipt import (
    NativePreparationReceipt,
    NativeReceiptError,
)
from invariant_clarification.service import (
    _attribution,
    _evidence,
    _native_proof,
    _publication,
    _responses,
    _storage_errors,
    _verification,
    artifacts,
)
from invariant_clarification.service._project import (
    DEMO_TRACEABILITY,
    Project,
    approved,
)
from invariant_clarification.service.models import (
    DemoPreparedCheckRequest,
    ReadinessResponse,
    StateResponse,
)


def _next_revision(project: Project) -> ClarificationSession:
    working = project.session.draft()
    working.advance_revision()
    return working


def _session_id(project_id: str, requested: str | None) -> str:
    if requested is not None:
        return requested
    if project_id == demo.DEFAULT_PROJECT_ID:
        return demo.DEFAULT_SESSION_ID
    return f'{project_id}-duplicate-removal'


def _question_id(session: ClarificationSession) -> str:
    if session.current_question is None:
        fail(ValueError, 'current question required')
    return session.current_question.question_id


def _last_decision_question_id(session: ClarificationSession) -> str:
    if not session.decisions:
        fail(ValueError, 'decision required')
    return session.decisions[-1].question_id


def _proposal(source: Mapping[str, object] | None) -> OracleCandidate | None:
    if source is None:
        return None
    if 'status' not in source:
        source = {'status': CandidateStatus.ACTIVE.value, **source}
    return OracleCandidate.from_dict(source)


def _require_approved_rule(session: ClarificationSession) -> None:
    if not approved(session):
        fail(ValueError, 'native preparation requires an approved rule')


# Keep the public operations under one lock and project binding.
class LocalVerificationService:  # noqa: WPS214
    """Share one project and session across local clients.

    A ProjectStateError requires the correct project and session. On a
    RevisionConflictError, reopen that pair and review the new state before
    submitting another decision. On WorkspaceReconciliationError, inspect
    the pending journal and Git history before retrying the same operation.
    """

    def __init__(
        self,
        database_path: str | Path,
        artifact_repository: _publication.ProjectRepository | None = None,
        *,
        project_root: str | Path | None = None,
    ) -> None:
        """Bind filesystem paths before a deferred SQLite connection can change them."""
        self._publication = _publication.Publication(
            Path(database_path).resolve(), artifact_repository, project_root
        )
        self._project: Project | None = None
        self._lock = RLock()

    # Keep repeated requirement IDs literal for source-level traceability.
    @Requirements(
        'invariant-clarification:CORE_APP_0004',
        'invariant-clarification:CORE_APP_0004.1',  # noqa: WPS226
    )
    def open_project(
        self,
        project_id: str = demo.DEFAULT_PROJECT_ID,
        session_id: str | None = None,
    ) -> StateResponse:
        """Bind on first success. A different binding raises ProjectStateError."""
        selected = _session_id(project_id, session_id)
        with self._lock:
            if self._project is not None:
                current = self._project.session
                if (current.project_id, current.session_id) != (project_id, selected):
                    fail(
                        ProjectStateError,
                        'service is bound to another project or session',
                    )
                # Failed revalidation cannot leave an older G2 grant usable.
                self._project = replace(self._project, authorization=None)
            restored = self._publication.open(project_id, selected)
            response = _responses.state_response(restored)
            self._project = restored
            return response

    @Requirements('invariant-clarification:CORE_APP_0004.1')
    def get_state(self) -> StateResponse:
        """Refresh state and withhold authorization if its binding no longer holds."""
        with self._lock:
            return _responses.state_response(self._refresh())

    @Requirements('invariant-clarification:CORE_APP_0004.1')
    def check_readiness(self) -> ReadinessResponse:
        """Refresh the same state as get_state before reporting readiness."""
        with self._lock:
            return _responses.readiness(self._refresh())

    @Requirements(
        'invariant-clarification:CORE_APP_0004.1',
        'invariant-clarification:CORE_APP_0005',  # noqa: WPS226
    )
    def apply_answer(  # noqa: PLR0913, WPS211 - preserve public answer parameters
        self,
        answer: ClarificationAnswer | str,
        expected_revision: StrictInt,
        question_id: str | None = None,
        *,
        source: str = 'user',
        basis: str = 'selected observation',
        proposed_candidate: Mapping[str, object] | None = None,
    ) -> StateResponse:
        """Require a candidate only for propose. A new candidate defaults to active."""
        with self._lock:
            current = self._at_revision(expected_revision)
            self._require_idle(current)
            working = current.session.draft()
            working.apply_answer(
                _question_id(working) if question_id is None else question_id,
                ClarificationAnswer(answer),
                source=_attribution.decision_source(source),
                basis=basis,
                proposed_candidate=_proposal(proposed_candidate),
            )
            return self._save_session(current, working)

    @Requirements(
        'invariant-clarification:CORE_APP_0004.1',
        'invariant-clarification:CORE_APP_0005',
    )
    def approve_rule(  # noqa: PLR0913, WPS211 - preserve public approval parameters
        self,
        candidate_id: str,
        expected_revision: StrictInt,
        *,
        scope: str,
        source: str,
        basis: str,
        question_id: str | None = None,
    ) -> StateResponse:
        """Record explicit approval and identify the decision supporting it."""
        with self._lock:
            current = self._at_revision(expected_revision)
            self._require_idle(current)
            working = current.session.draft()
            working.approve_rule(
                candidate_id=candidate_id,
                scope=scope,
                source=_attribution.decision_source(source),
                basis=basis,
                question_id=_last_decision_question_id(working)
                if question_id is None
                else question_id,
            )
            return self._save_session(current, working)

    def start_native_preparation(self, *, expected_revision: int) -> StateResponse:
        """Switch to project-file preparation and discard prior demo evidence."""
        with self._lock:
            current = self._at_revision(expected_revision)
            self._require_workspace()
            _require_approved_rule(current.session)
            self._require_idle(current)
            if current.preparation is not _native_proof.Preparation.DEMO:
                return self.get_state()
            return self._save(
                replace(
                    current,
                    session=_next_revision(current),
                    evidence=None,
                    authorization=None,
                    preparation=_native_proof.Preparation.AWAITING,
                )
            )

    def native_verification_set(
        self, binding: reqstool_binding.ReqstoolBinding
    ) -> GeneratedVerificationSet:
        """Generate the approved rule under the validated Reqstool IDs."""
        with self._lock:
            session = self._current().session
            _require_approved_rule(session)
            return _verification.build_verification(session, binding.qualified_trace())

    @Requirements('invariant-clarification:CORE_APP_0005')
    def publish_native_preparation(
        self,
        receipt: NativePreparationReceipt,
        edits: Sequence[artifacts.NativeArtifactEdit],
        *,
        expected_revision: int,
    ) -> StateResponse:
        """Bind validated files, including unchanged ones, before authorization."""
        with self._lock:
            current = self._at_revision(expected_revision)
            self._require_workspace()
            if current.preparation is _native_proof.Preparation.DEMO:
                fail(
                    PersistenceConflictError,
                    'start native preparation before publishing',
                )
            if receipt.scope.session_id != current.session.session_id:
                fail(
                    NativeReceiptError,
                    'native preparation belongs to another session',
                )
            verification = self.native_verification_set(receipt.requirement)
            edits = tuple(edits)
            proof = _native_proof.NativeProof.capture(receipt, verification, edits)
            evidence = _evidence.Evidence.native(
                receipt, verification.requirement_revision
            )
            return self._save(
                replace(
                    current,
                    session=_next_revision(current),
                    verification=verification,
                    authorization=evidence.authorize(verification),
                    evidence=evidence,
                    preparation=proof,
                ),
                edits,
            )

    @Requirements('invariant-clarification:CORE_APP_0005')
    def record_prepared_checks(
        self,
        checks: Sequence[Mapping[str, object] | DemoPreparedCheckRequest],
        *,
        change_id: str,
        basis_id: str,
        expected_revision: StrictInt,
    ) -> StateResponse:
        """Record demo results for the observed revision, including failed checks."""
        with self._lock:
            current = self._at_revision(expected_revision)
            if (
                current.preparation is not _native_proof.Preparation.DEMO
                or current.verification.requirement_id != DEMO_TRACEABILITY[0]
            ):
                fail(
                    PersistenceConflictError,
                    'native preparation cannot use demo checks',
                )
            evidence = _evidence.Evidence.demo(
                current.verification.requirement_revision, checks, change_id, basis_id
            )
            draft = replace(
                current,
                session=_next_revision(current),
                evidence=evidence,
                authorization=None,
            )
            return self._save(draft.with_authorization())

    def _refresh(self) -> Project:
        project = self._current()
        self._project = replace(
            project,
            authorization=None,
            binding_error='storage_unavailable',
        )
        try:
            with _storage_errors.redact_storage_errors():
                self._project = self._publication.restore(project, refresh=True)
        except _storage_errors.StorageOperationError:
            return self._project
        except PersistenceConflictError:
            self._project = replace(self._project, binding_error='workspace_drift')
        except (OSError, RuntimeError):
            self._project = replace(
                self._project, binding_error='workspace_unavailable'
            )
        return self._project

    def _save_session(
        self, current: Project, working: ClarificationSession
    ) -> StateResponse:
        draft = replace(
            current,
            session=working,
            verification=_verification.build_verification(working, DEMO_TRACEABILITY),
            authorization=None,
        )
        return self._save(draft.with_authorization())

    def _save(
        self,
        draft: Project,
        edits: Sequence[artifacts.NativeArtifactEdit] | None = None,
    ) -> StateResponse:
        self._project = self._publication.save(
            replace(draft, binding_error=None), edits
        )
        return _responses.state_response(self._project)

    def _require_workspace(self) -> None:
        if not self._publication.uses_workspace:
            fail(
                PersistenceConflictError, 'native preparation requires the project root'
            )

    def _require_idle(self, project: Project) -> None:
        if self._publication.pending(project):
            fail(PersistenceConflictError, 'workspace operation is pending')

    def _at_revision(self, expected: int) -> Project:
        project = self._current()
        if (
            not isinstance(expected, int)
            or isinstance(expected, bool)
            or expected != project.session.revision
        ):
            fail(
                RevisionConflictError,
                'expected revision does not match current revision',
            )
        return project

    def _current(self) -> Project:
        if self._project is None:
            fail(ProjectStateError, 'project is not open')
        return self._project
