"""State-owning service operations and the unified MCP application API."""
# flake8: noqa: WPS204, WPS211, WPS214, WPS226, WPS430, WPS602

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import partial, wraps
from hashlib import sha256
from pathlib import Path
from re import fullmatch
from typing import Any, cast

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from reqstool_python_decorators.decorators.decorators import Requirements
from sqlalchemy.exc import SQLAlchemyError

from invariant_clarification import (
    AtddVerificationWrapper,
    DecisionBasisEvidence,
    GeneratedVerificationSet,
    ImplementationAuthorization,
    OpenSpecChangeEvidence,
    PreparedCheckEvidence,
    RequirementRevision,
    assess_readiness,
    authorize_implementation,
    generate_verification_set,
)
from invariant_clarification._reqstool_export import QUALIFIED_PATTERN
from invariant_clarification.atdd_preparation import NodeOutcome
from invariant_clarification.demo import duplicate_removal_session
from invariant_clarification.domain.candidates import OracleCandidate, Property
from invariant_clarification.domain.enums import ClarificationAnswer, PropertyStatus
from invariant_clarification.domain.errors import PersistenceConflictError, fail
from invariant_clarification.native_preparation_receipt import (
    NativePreparationReceipt,
    NativeReceiptError,
)
from invariant_clarification.persistence.schema import WorkspaceWriteIntent
from invariant_clarification.persistence.sqlite import (
    SessionStore,
    WorkspaceWriteJournal,
)
from invariant_clarification.reqstool_binding import ReqstoolBinding
from invariant_clarification.service.artifacts import (
    ArtifactRecord,
    ArtifactRepository,
    NativeArtifactEdit,
    SQLiteArtifactRepository,
    WorkspaceArtifactRepository,
    WorkspaceWriteRejectedError,
    native_file_metadata,
)
from invariant_clarification.service.models import (
    ReadinessDiagnosticResponse,
    ReadinessResponse,
    StateResponse,
)
from invariant_clarification.session import ClarificationSession

_DEFAULT_PROJECT_ID = 'kt-02-control-scenario'
_DEFAULT_SESSION_ID = 'kt-02-demo'
_DEMO_TRACEABILITY = ('CORE_APP_0001', ('SVC_CORE_APP_0001',))

_NATIVE_PREPARATION = 'native_preparation'
_NATIVE_FILES = 'native_files'


@dataclass(frozen=True, slots=True)
class _NativeEvidence:
    """Prepared native check outcomes and their operation-specific traceability."""

    change: OpenSpecChangeEvidence
    basis: DecisionBasisEvidence
    checks: tuple[PreparedCheckEvidence, ...]


class LocalVerificationService:
    """Own one project's clarification session and its SQLite snapshots."""

    def __init__(
        self,
        database_path: str | Path,
        artifact_repository: ArtifactRepository | None = None,
        *,
        project_root: str | Path | None = None,
    ) -> None:
        """Create a service backed by SQLite and optional workspace projections."""
        if artifact_repository is not None and project_root is not None:
            fail(ValueError, 'choose artifact repository or project root')
        self._store = SessionStore(database_path)
        self._workspace_journal = WorkspaceWriteJournal(database_path)
        if artifact_repository is not None:
            self._artifact_repository = artifact_repository
        elif project_root is not None:
            self._artifact_repository = WorkspaceArtifactRepository(
                project_root,
                sqlite_path=database_path,
            )
        else:
            self._artifact_repository = SQLiteArtifactRepository(database_path)
        self._session: ClarificationSession | None = None
        self._verification_set: GeneratedVerificationSet | None = None
        self._authorization: ImplementationAuthorization | None = None
        self._change_evidence: OpenSpecChangeEvidence | None = None
        self._basis_evidence: DecisionBasisEvidence | None = None
        self._prepared_checks: tuple[PreparedCheckEvidence, ...] = ()
        self._managed_artifacts: tuple[ArtifactRecord, ...] = ()
        self._workspace_commit_id: str | None = None
        self._native_preparation: dict[str, object] | None = None

    @Requirements(
        'invariant-clarification:CORE_APP_0004',
        'invariant-clarification:CORE_APP_0004.1',
    )
    def open_project(
        self,
        project_id: str = _DEFAULT_PROJECT_ID,
        session_id: str | None = None,
    ) -> StateResponse:
        """Open an existing project or create its duplicate-removal session."""
        if session_id is not None:
            resolved_session_id = session_id
        elif project_id == _DEFAULT_PROJECT_ID:
            resolved_session_id = _DEFAULT_SESSION_ID
        else:
            resolved_session_id = f'{project_id}-duplicate-removal'
        try:
            session = self._store.load(resolved_session_id)
        except KeyError:
            session = None
        if session is not None and session.project_id != project_id:
            fail(ValueError, 'project does not match stored session')
        self._authorization = None
        self._managed_artifacts = ()
        self._workspace_commit_id = None
        self._change_evidence = None
        self._basis_evidence = None
        self._prepared_checks = ()
        self._native_preparation = None
        if session is None:
            session, _ = duplicate_removal_session()
            snapshot = session.to_dict()
            snapshot['project_id'] = project_id
            snapshot['session_id'] = resolved_session_id
            session = ClarificationSession.from_dict(snapshot)
            self._session = session
            self._verification_set = self._build_verification_set(session)
            self._authorization = self._build_authorization_if_ready(
                session,
                self._verification_set,
            )
            self._store.save_snapshot(session, self._artifact_state())
        self._session = session
        self._restore_or_create_artifacts(session)
        return self._state_response()

    @Requirements('invariant-clarification:CORE_APP_0004.1')
    def get_state(self) -> StateResponse:
        """Return the complete current project state."""
        self._refresh_workspace_binding()
        return self._state_response()

    @Requirements(
        'invariant-clarification:CORE_APP_0004.1',
        'invariant-clarification:CORE_APP_0005',
    )
    def apply_answer(  # noqa: PLR0913
        self,
        answer: ClarificationAnswer | str,
        expected_revision: int,
        question_id: str | None = None,
        *,
        source: str = 'user',
        basis: str = 'selected observation',
        proposed_candidate: Mapping[str, object] | None = None,
    ) -> StateResponse:
        """Apply one answer after checking the client's expected revision."""
        session = self._require_session()
        self._check_revision(session, expected_revision)
        if self._workspace_journal.is_pending(session.session_id):
            fail(PersistenceConflictError, 'workspace operation is pending')
        resolved_question_id = question_id or self._question_id(session)
        resolved_answer = (
            answer
            if isinstance(answer, ClarificationAnswer)
            else ClarificationAnswer(answer)
        )
        working = ClarificationSession.from_dict(session.to_dict())
        candidate = (
            None
            if proposed_candidate is None
            else OracleCandidate.from_dict(proposed_candidate)
        )
        working.apply_answer(
            resolved_question_id,
            resolved_answer,
            source=source,
            basis=basis,
            proposed_candidate=candidate,
        )
        verification_set = self._build_verification_set(working)
        authorization = self._build_authorization_if_ready(
            working,
            verification_set,
        )
        self._managed_artifacts = self._save_transition(
            working,
            verification_set,
            authorization,
            self._artifact_state(verification_set, authorization),
        )
        self._session = working
        self._verification_set = verification_set
        self._authorization = authorization
        return self._state_response()

    @Requirements(
        'invariant-clarification:CORE_APP_0004.1',
        'invariant-clarification:CORE_APP_0005',
    )
    def approve_rule(  # noqa: PLR0913, PLR0917
        self,
        candidate_id: str,
        expected_revision: int,
        scope: str,
        source: str,
        basis: str,
        question_id: str | None = None,
    ) -> StateResponse:
        """Approve a candidate rule after checking the expected revision."""
        session = self._require_session()
        self._check_revision(session, expected_revision)
        resolved_question_id = question_id or self._last_decision_question_id(session)
        working = ClarificationSession.from_dict(session.to_dict())
        working.approve_rule(
            candidate_id=candidate_id,
            scope=scope,
            source=source,
            basis=basis,
            question_id=resolved_question_id,
        )
        verification_set = self._build_verification_set(working)
        authorization = self._build_authorization_if_ready(
            working,
            verification_set,
        )
        managed_artifacts = self._save_transition(
            working,
            verification_set,
            authorization,
            self._artifact_state(verification_set, authorization),
        )
        self._session = working
        self._verification_set = verification_set
        self._authorization = authorization
        self._managed_artifacts = managed_artifacts
        return self._state_response()

    def start_native_preparation(self, *, expected_revision: int) -> StateResponse:
        """Choose the native gate before proof exists."""
        session = self._require_session()
        self._check_revision(session, expected_revision)
        if not isinstance(self._artifact_repository, WorkspaceArtifactRepository):
            fail(
                PersistenceConflictError, 'native preparation requires the project root'
            )
        if not self._has_approved_rule(session):
            fail(ValueError, 'native preparation requires an approved rule')
        if self._workspace_journal.is_pending(session.session_id):
            fail(PersistenceConflictError, 'workspace operation is pending')
        if self._native_preparation is not None:
            return self.get_state()

        working = ClarificationSession.from_dict(session.to_dict())
        working._advance_revision()  # noqa: SLF001
        verification = self._require_verification_set()
        snapshot = self._artifact_state(verification, prepared_checks=())
        snapshot.update(change=None, basis=None)
        snapshot[_NATIVE_PREPARATION] = {}
        self._save_transition(working, verification, None, snapshot)
        self._session = working
        self._authorization = None
        self._change_evidence = None
        self._basis_evidence = None
        self._prepared_checks = ()
        self._native_preparation = {}
        return self._state_response()

    def native_verification_set(
        self, binding: ReqstoolBinding
    ) -> GeneratedVerificationSet:
        """Generate the current approved rule under the validated Reqstool IDs."""
        session = self._require_session()
        if not self._has_approved_rule(session):
            fail(ValueError, 'native preparation requires an approved rule')
        svc_ids = binding.svc_ids
        if not svc_ids or any(
            not fullmatch(QUALIFIED_PATTERN, entry)
            for entry in (binding.requirement_id, *svc_ids)
        ):
            fail(ValueError, 'qualified native requirement and SVC IDs required')
        return self._build_verification_set(session, (binding.requirement_id, svc_ids))

    @Requirements('invariant-clarification:CORE_APP_0005')
    def record_native_preparation(
        self,
        receipt: NativePreparationReceipt,
        edits: Sequence[NativeArtifactEdit],
        *,
        expected_revision: int,
    ) -> StateResponse:
        """Publish exact approved native edits using trusted in-process evidence."""
        session = self._require_session()
        self._check_revision(session, expected_revision)
        if not isinstance(self._artifact_repository, WorkspaceArtifactRepository):
            fail(
                PersistenceConflictError, 'native preparation requires the project root'
            )
        if self._native_preparation is None:
            fail(PersistenceConflictError, 'start native preparation before publishing')
        if receipt.scope.session_id != session.session_id:
            fail(NativeReceiptError, 'native preparation belongs to another session')
        verification = self.native_verification_set(receipt.requirement)
        edits = tuple(edits)
        metadata = native_file_metadata(edits)
        prepared_files = {edit.path: edit.after for edit in edits}
        receipt.require_publication(verification, prepared_files)
        evidence = self._native_evidence(receipt, verification.requirement_revision)
        authorization = authorize_implementation(
            change=evidence.change,
            basis=evidence.basis,
            requirement_revisions=(verification.requirement_revision,),
            prepared_checks=evidence.checks,
            verification_set=verification,
        )
        native_preparation: dict[str, object] = {
            'receipt': {
                **receipt.as_record(),
                'normative_paths': list(receipt.scope.normative_paths),
                'requirement_description_sha256': sha256(
                    receipt.requirement.description.encode()
                ).hexdigest(),
            },
            _NATIVE_FILES: metadata,
        }
        snapshot = self._artifact_state(
            verification,
            authorization,
            change=evidence.change,
            basis=evidence.basis,
            prepared_checks=evidence.checks,
        )
        snapshot[_NATIVE_PREPARATION] = native_preparation
        working = ClarificationSession.from_dict(session.to_dict())
        working._advance_revision()  # noqa: SLF001
        self._managed_artifacts = self._save_transition(
            working, verification, authorization, snapshot, native_edits=edits
        )
        self._session = working
        self._verification_set = verification
        self._authorization = authorization
        self._change_evidence = evidence.change
        self._basis_evidence = evidence.basis
        self._prepared_checks = evidence.checks
        self._native_preparation = native_preparation
        return self._state_response()

    @Requirements('invariant-clarification:CORE_APP_0005')
    def record_prepared_checks(
        self,
        checks: Sequence[Mapping[str, object]],
        *,
        change_id: str,
        basis_id: str,
        expected_revision: int | None = None,
    ) -> StateResponse:
        """Record external check evidence and authorize G2 when it passes."""
        session = self._require_session()
        if expected_revision is not None:
            self._check_revision(session, expected_revision)
        verification_set = self._require_verification_set()
        if (
            self._native_preparation is not None
            or verification_set.requirement_id != _DEMO_TRACEABILITY[0]
        ):
            fail(PersistenceConflictError, 'native preparation cannot use demo checks')
        if not checks or isinstance(checks, (str, bytes, bytearray)):
            fail(ValueError, 'prepared checks required')
        typed_checks = tuple(
            self._prepared_check_from_mapping(check) for check in checks
        )
        requirement = verification_set.requirement_revision
        change = OpenSpecChangeEvidence(
            change_id=change_id,
            scope=requirement.scope,
            requirement_id=requirement.requirement_id,
            revision=requirement.revision,
            svc_ids=requirement.svc_ids,
        )
        basis = DecisionBasisEvidence(
            basis_id=basis_id,
            scope=requirement.scope,
            requirement_id=requirement.requirement_id,
            revision=requirement.revision,
            svc_ids=requirement.svc_ids,
        )
        self._validate_prepared_checks(typed_checks, change, requirement)
        working = ClarificationSession.from_dict(session.to_dict())
        working._advance_revision()  # noqa: SLF001
        next_verification_set = self._build_verification_set(working)
        authorization = self._build_authorization_if_ready(
            working,
            next_verification_set,
            change=change,
            basis=basis,
            checks=typed_checks,
        )
        managed_artifacts = self._save_transition(
            working,
            next_verification_set,
            authorization,
            self._artifact_state(
                next_verification_set,
                authorization,
                change=change,
                basis=basis,
                prepared_checks=typed_checks,
            ),
        )
        self._session = working
        self._verification_set = next_verification_set
        self._authorization = authorization
        self._change_evidence = change
        self._basis_evidence = basis
        self._prepared_checks = typed_checks
        self._managed_artifacts = managed_artifacts
        return self._state_response()

    @Requirements('invariant-clarification:CORE_APP_0004.1')
    def check_readiness(self) -> ReadinessResponse:
        """Return verification, clarification, and G2 readiness diagnostics."""
        self._refresh_workspace_binding()
        return self._readiness()

    def _readiness(self) -> ReadinessResponse:
        session = self._require_session()
        verification_set = self._require_verification_set()
        diagnostics: list[ReadinessDiagnosticResponse] = []
        technical = assess_readiness(verification_set)
        diagnostics.extend(
            ReadinessDiagnosticResponse(
                code=f'verification_{entry.code.lower()}',
                message=entry.message,
            )
            for entry in technical.diagnostics
        )
        if session.current_question is not None:
            diagnostics.append(
                ReadinessDiagnosticResponse(
                    code='open_question',
                    message='Resolve the current clarification question.',
                ),
            )
        if session.property_spec.status is not PropertyStatus.APPROVED:
            diagnostics.append(
                ReadinessDiagnosticResponse(
                    code='rule_not_approved',
                    message='Approve one candidate rule.',
                ),
            )
        if self._authorization is None:
            diagnostics.append(
                ReadinessDiagnosticResponse(
                    code='g2_not_authorized',
                    message='Create a traceable G2 implementation authorization.',
                ),
            )
        return ReadinessResponse(ready=not diagnostics, diagnostics=diagnostics)

    def _state_response(self) -> StateResponse:
        session = self._require_session()
        readiness = self._readiness()
        snapshot = session.to_dict()
        verification_set = self._require_verification_set()
        verification_snapshot = self._verification_set_dict(verification_set)
        authorization_snapshot = self._authorization_dict(self._authorization)
        artifact_results = [
            {
                'artifact_id': f'{verification_set.requirement_id}:verification-set',
                'revision_id': (
                    f'{verification_set.requirement_id}:verification-set:'
                    f'{session.revision}'
                ),
                'kind': 'verification_set_revision',
                'project_id': session.project_id,
                'session_id': session.session_id,
                'source_verification_set_revision': verification_set.revision,
                'status': 'ready' if readiness.ready else 'blocked',
                'revision': session.revision,
                'payload': verification_snapshot,
                'artifact': verification_snapshot,
            },
            *[
                {
                    'artifact_id': approval['candidate_id'],
                    'revision_id': f'{approval["candidate_id"]}:{session.revision}',
                    'kind': 'approved_rule',
                    'project_id': session.project_id,
                    'session_id': session.session_id,
                    'source_verification_set_revision': verification_set.revision,
                    'status': 'committed',
                    'revision': session.revision,
                    'payload': approval,
                    'artifact': approval,
                }
                for approval in cast(list[dict[str, Any]], snapshot['approvals'])
            ],
            *(
                self._artifact_result(record)
                for record in self._managed_artifacts
                if self._authorization is not None
            ),
        ]
        if authorization_snapshot is not None:
            artifact_results.append(
                {
                    'artifact_id': f'{session.session_id}:authorization',
                    'revision_id': (
                        f'{session.session_id}:authorization:{session.revision}'
                    ),
                    'kind': 'g2_authorization',
                    'project_id': session.project_id,
                    'session_id': session.session_id,
                    'source_verification_set_revision': verification_set.revision,
                    'status': 'authorized',
                    'revision': session.revision,
                    'payload': authorization_snapshot,
                    'artifact': authorization_snapshot,
                },
            )
        return StateResponse.model_validate(
            {
                'project_id': session.project_id,
                'session_id': session.session_id,
                'project_revision': session.revision,
                'session_revision': session.revision,
                'artifact_revision': session.revision,
                'property_spec': snapshot['property_spec'],
                'candidates': snapshot['candidates'],
                'current_question': self._current_question(
                    cast(dict[str, Any], snapshot),
                ),
                'observations': snapshot['evaluated_observations'],
                'evaluated_observations': snapshot['evaluated_observations'],
                'decisions': snapshot['decisions'],
                'readiness': readiness,
                'artifact_results': artifact_results,
                'source_references': snapshot['source_references'],
                'verification_set': verification_snapshot,
                'authorization': authorization_snapshot,
            },
        )

    def _artifact_result(self, record: ArtifactRecord) -> dict[str, object]:
        """Convert an adapter record to the public response shape."""
        payload = dict(record.payload)
        artifact: dict[str, object] | None = payload
        if self._native_preparation is not None and record.kind in {
            'requirement',
            'verification',
            'authorization',
        }:
            # Native projections intentionally carry references, not response models.
            artifact = None
        elif record.kind == 'change' and _NATIVE_PREPARATION in payload:
            artifact = self._change_dict(self._change_evidence)
        return {
            'artifact_id': record.artifact_id,
            'revision_id': record.revision_id,
            'kind': record.kind,
            'project_id': record.project_id,
            'session_id': record.session_id,
            'source_verification_set_revision': (
                record.source_verification_set_revision
            ),
            'status': record.status,
            'revision': record.revision,
            'payload': payload,
            'commit_id': record.commit_id,
            'changed_paths': list(record.changed_paths),
            'artifact': artifact,
        }

    def _save_transition(
        self,
        session: ClarificationSession,
        verification_set: GeneratedVerificationSet,
        authorization: ImplementationAuthorization | None,
        snapshot: dict[str, object],
        *,
        native_edits: Sequence[NativeArtifactEdit] | None = None,
    ) -> tuple[ArtifactRecord, ...]:
        repository = self._artifact_repository
        if not isinstance(repository, WorkspaceArtifactRepository) and (
            self._workspace_commit_id is not None
            or self._workspace_journal.is_pending(session.session_id)
        ):
            fail(
                PersistenceConflictError, 'workspace binding requires the project root'
            )
        if authorization is None:
            if self._workspace_commit_id is not None:
                snapshot['workspace_commit_id'] = self._workspace_commit_id
            self._store.save_snapshot(session, snapshot)
            return self._managed_artifacts
        records = self._apply_artifact_revision(
            session,
            verification_set,
            authorization,
            snapshot,
            native_edits=native_edits,
        )
        commit_id = records[0].commit_id
        self._store.save_snapshot(session, snapshot, workspace_commit_id=commit_id)
        self._workspace_commit_id = commit_id
        return records

    @Requirements('invariant-clarification:CORE_APP_0003.3')
    def _apply_artifact_revision(
        self,
        session: ClarificationSession,
        verification_set: GeneratedVerificationSet,
        authorization: ImplementationAuthorization,
        snapshot: dict[str, object],
        *,
        native_edits: Sequence[NativeArtifactEdit] | None,
    ) -> tuple[ArtifactRecord, ...]:
        """Commit all managed G2 artifacts through the repository adapter."""
        native_preparation = cast(
            dict[str, Any] | None, snapshot.get(_NATIVE_PREPARATION)
        )
        native_receipt = (
            native_preparation['receipt'] if native_preparation is not None else None
        )
        artifacts = self._managed_payloads(
            session, verification_set, authorization, native_receipt=native_receipt
        )
        if len({artifact['artifact_id'] for artifact in artifacts.values()}) != len(
            artifacts
        ):
            fail(ValueError, 'artifact identifiers must be unique')
        repository = self._artifact_repository
        expected = self._managed_artifacts[0].revision if self._managed_artifacts else 0
        apply_revision = repository.apply_revision
        pending = None
        if isinstance(repository, WorkspaceArtifactRepository):
            pending = self._begin_workspace_transition(
                session,
                snapshot,
                repository,
                expected,
                native_base=native_receipt['base_commit'] if native_receipt else None,
            )
            expected = pending.expected_managed_revision
            apply_revision = partial(
                repository.apply_revision,
                recovery=pending,
                native_edits=native_edits,
                start_publication=(
                    partial(
                        self._workspace_journal.start_publication,
                        session.session_id,
                        pending.operation_id,
                    )
                    if pending.operation_id is not None
                    else None
                ),
                bind_commit=partial(
                    self._workspace_journal.bind_commit, session.session_id
                ),
            )
        try:
            return apply_revision(
                project_id=session.project_id,
                session_id=session.session_id,
                revision=session.revision,
                expected_revision=expected,
                source_verification_set_revision=verification_set.revision,
                artifacts=artifacts,
            )
        except (OSError, RuntimeError) as error:
            rolled_back = isinstance(error, WorkspaceWriteRejectedError)
            if (
                (rolled_back or native_edits is not None)
                and pending is not None
                and pending.operation_id is not None
            ):
                self._workspace_journal.cancel(
                    session.session_id,
                    pending.operation_id,
                    unstarted_only=not rolled_back,
                )
            raise

    def _begin_workspace_transition(
        self,
        session: ClarificationSession,
        snapshot: dict[str, object],
        repository: WorkspaceArtifactRepository,
        expected: int,
        *,
        native_base: str | None,
    ) -> WorkspaceWriteIntent:
        retry = self._workspace_journal.is_pending(session.session_id)
        base = (
            native_base
            if native_base is not None and retry
            else repository.workspace_head(native=native_base is not None)
        )
        if native_base is not None and base != native_base:
            fail(
                PersistenceConflictError,
                'native preparation has a stale workspace base',
            )
        if self._workspace_commit_id is not None and not retry:
            self._authorization = None
            stored = repository.load_latest(
                project_id=session.project_id,
                session_id=session.session_id,
            )
            if stored[0].commit_id != self._workspace_commit_id:
                fail(
                    PersistenceConflictError, 'prior workspace commit no longer matches'
                )
            expected = stored[0].revision
        pending = self._workspace_journal.begin(
            session,
            snapshot,
            source_revision=self._require_session().revision,
            base=(expected, base),
        )
        if native_base is not None and pending.base_commit != native_base:
            fail(
                PersistenceConflictError, 'native preparation differs from pending base'
            )
        self._authorization = None
        return pending

    def _managed_payloads(
        self,
        session: ClarificationSession,
        verification_set: GeneratedVerificationSet,
        authorization: ImplementationAuthorization,
        *,
        native_receipt: Mapping[str, object] | None,
    ) -> dict[str, dict[str, object]]:
        requirement = verification_set.requirement_revision
        native = native_receipt is not None
        change = self._change_dict(authorization.change)
        if native_receipt is not None and change is not None:
            change[_NATIVE_PREPARATION] = native_receipt
        return {
            'requirement': {
                'artifact_id': requirement.requirement_id,
                'status': 'committed',
                'payload': (
                    self._requirement_reference(requirement)
                    if native
                    else self._requirement_dict(requirement)
                ),
            },
            'verification': {
                'artifact_id': f'{verification_set.requirement_id}:verification',
                'status': 'committed',
                'payload': (
                    self._native_verification_reference(verification_set)
                    if native
                    else self._verification_set_dict(verification_set)
                ),
            },
            'change': {
                'artifact_id': authorization.change.change_id,
                'status': 'committed',
                'payload': change,
            },
            'decision': {
                'artifact_id': authorization.basis.basis_id,
                'status': 'committed',
                'payload': self._basis_dict(authorization.basis),
            },
            'authorization': {
                'artifact_id': f'{session.session_id}:authorization',
                'status': 'authorized',
                'payload': self._authorization_dict(authorization, native=native),
            },
        }

    def _build_verification_set(
        self,
        session: ClarificationSession,
        traceability: tuple[str, tuple[str, ...]] = _DEMO_TRACEABILITY,
    ) -> GeneratedVerificationSet:
        """Generate artifacts from the selected clarification candidate."""
        selected_ids = {approval.candidate_id for approval in session.approvals}
        selected = next(
            (
                candidate
                for candidate in session.candidates
                if candidate.candidate_id in selected_ids
            ),
            next(
                (
                    candidate
                    for candidate in session.candidates
                    if candidate.candidate_id == 'C2'
                    and candidate.status.value == 'active'
                ),
                session.candidates[0],
            ),
        )
        requirement = RequirementRevision(
            requirement_id=traceability[0],
            revision=session.property_spec.revision,
            description=session.property_spec.description,
            scope=session.property_spec.scope,
            required_data=session.property_spec.required_data,
            svc_ids=traceability[1],
            interpretation=selected.interpretation,
            applicability_expression=selected.applicability_expression,
            sufficiency_expression=selected.sufficiency_expression,
            predicate_expression=selected.predicate_expression,
        )
        verification_set = generate_verification_set(requirement)
        if session.property_spec.status is PropertyStatus.APPROVED:
            property_model = replace(
                verification_set.property,
                status=PropertyStatus.APPROVED,
            )
            generated_candidate = replace(
                verification_set.candidate,
                status=selected.status,
            )
            wrapper = AtddVerificationWrapper(
                requirement_id=verification_set.requirement_id,
                svc_ids=verification_set.svc_ids,
                generated_set_revision=verification_set.revision,
                candidate=generated_candidate,
            )
            verification_set = replace(
                verification_set,
                property=property_model,
                candidate=generated_candidate,
                wrapper=wrapper,
            )
        return verification_set

    @staticmethod
    def _native_evidence(
        receipt: NativePreparationReceipt,
        requirement: RequirementRevision,
    ) -> _NativeEvidence:
        """Map ready case outcomes without treating a known mismatch as a pass."""
        revisions = dict(receipt.requirement.svc_revisions)
        nodes = {case.node_id for case in receipt.checks}
        outcomes = (NodeOutcome.PASSED, NodeOutcome.EXPECTED_MISMATCH)
        if (
            not revisions
            or {case.svc_id for case in receipt.checks} != revisions.keys()
            or len(nodes) != len(receipt.checks)
            or any(
                revisions[case.svc_id] != case.svc_revision
                or case.outcome not in outcomes
                for case in receipt.checks
            )
        ):
            fail(NativeReceiptError, 'native receipt has incomplete or blocked cases')
        fields = (
            requirement.scope,
            requirement.requirement_id,
            requirement.revision,
            requirement.svc_ids,
        )
        change_id = receipt.scope.change_id
        return _NativeEvidence(
            change=OpenSpecChangeEvidence(change_id, *fields),
            basis=DecisionBasisEvidence(receipt.scope.decision_id, *fields),
            checks=tuple(
                PreparedCheckEvidence(
                    case.node_id,
                    change_id,
                    *fields,
                    passed=case.outcome is NodeOutcome.PASSED,
                    expected_mismatch=case.outcome is NodeOutcome.EXPECTED_MISMATCH,
                )
                for case in receipt.checks
            ),
        )

    @staticmethod
    def _prepared_check_from_mapping(
        source: Mapping[str, object],
    ) -> PreparedCheckEvidence:
        """Parse one external prepared-check record."""
        if not isinstance(source, Mapping):
            fail(TypeError, 'prepared check mapping required')
        return PreparedCheckEvidence(
            check_id=cast(str, source.get('check_id')),
            change_id=cast(str, source.get('change_id')),
            scope=cast(str, source.get('scope')),
            requirement_id=cast(str, source.get('requirement_id')),
            revision=cast(int, source.get('revision')),
            svc_ids=tuple(
                cast(Sequence[str], source.get('svc_ids')),
            ),
            passed=cast(bool, source.get('passed')),
        )

    @staticmethod
    def _stored_prepared_check(source: Mapping[str, object]) -> PreparedCheckEvidence:
        """Restore trusted preparation classification from the service snapshot."""
        return replace(
            LocalVerificationService._prepared_check_from_mapping(source),
            expected_mismatch=cast(bool, source.get('expected_mismatch', False)),
        )

    @staticmethod
    def _validate_prepared_checks(
        checks: Sequence[PreparedCheckEvidence],
        change: OpenSpecChangeEvidence,
        requirement: RequirementRevision,
    ) -> None:
        """Validate external checks against the current traceability scope."""
        expected = (
            requirement.requirement_id,
            requirement.revision,
            requirement.svc_ids,
        )
        for check in checks:
            if (
                check.change_id != change.change_id
                or check.scope != requirement.scope
                or (check.requirement_id, check.revision, check.svc_ids) != expected
            ):
                fail(ValueError, 'prepared check evidence does not match scope')

    def _build_authorization_if_ready(
        self,
        session: ClarificationSession | None = None,
        verification_set: GeneratedVerificationSet | None = None,
        *,
        change: OpenSpecChangeEvidence | None = None,
        basis: DecisionBasisEvidence | None = None,
        checks: Sequence[PreparedCheckEvidence] | None = None,
    ) -> ImplementationAuthorization | None:
        """Create G2 only from technically prepared check evidence."""
        session = session or self._require_session()
        verification_set = verification_set or self._require_verification_set()
        if session.property_spec.status is not PropertyStatus.APPROVED:
            return None
        if session.current_question is not None or not session.approvals:
            return None
        change = change or self._change_evidence
        basis = basis or self._basis_evidence
        checks = tuple(checks) if checks is not None else self._prepared_checks
        if change is None or basis is None or not checks:
            return None
        if any(not check.prepared for check in checks):
            return None
        try:
            return authorize_implementation(
                change=change,
                basis=basis,
                requirement_revisions=(verification_set.requirement_revision,),
                prepared_checks=checks,
                verification_set=verification_set,
            )
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _change_dict(
        change: OpenSpecChangeEvidence | None,
    ) -> dict[str, object] | None:
        """Serialize external change evidence."""
        if change is None:
            return None
        return {
            'change_id': change.change_id,
            'scope': change.scope,
            'requirement_id': change.requirement_id,
            'revision': change.revision,
            'svc_ids': list(change.svc_ids),
        }

    @staticmethod
    def _basis_dict(
        basis: DecisionBasisEvidence | None,
    ) -> dict[str, object] | None:
        """Serialize external decision basis evidence."""
        if basis is None:
            return None
        return {
            'basis_id': basis.basis_id,
            'scope': basis.scope,
            'requirement_id': basis.requirement_id,
            'revision': basis.revision,
            'svc_ids': list(basis.svc_ids),
        }

    @staticmethod
    def _check_dict(check: PreparedCheckEvidence) -> dict[str, object]:
        """Serialize one external prepared check."""
        return {
            'check_id': check.check_id,
            'change_id': check.change_id,
            'scope': check.scope,
            'requirement_id': check.requirement_id,
            'revision': check.revision,
            'svc_ids': list(check.svc_ids),
            'passed': check.passed,
            **({'expected_mismatch': True} if check.expected_mismatch else {}),
        }

    def _artifact_state(
        self,
        verification_set: GeneratedVerificationSet | None = None,
        authorization: ImplementationAuthorization | None = None,
        *,
        change: OpenSpecChangeEvidence | None = None,
        basis: DecisionBasisEvidence | None = None,
        prepared_checks: Sequence[PreparedCheckEvidence] | None = None,
    ) -> dict[str, object]:
        """Build the persisted artifact snapshot for the current session."""
        if verification_set is None:
            verification_set = self._require_verification_set()
            authorization = self._authorization
        if change is None:
            change = self._change_evidence
        if basis is None:
            basis = self._basis_evidence
        if prepared_checks is None:
            prepared_checks = self._prepared_checks
        return {
            'verification_set': self._verification_set_dict(verification_set),
            'authorization': self._authorization_dict(authorization),
            'change': self._change_dict(change),
            'basis': self._basis_dict(basis),
            'prepared_checks': [self._check_dict(check) for check in prepared_checks],
        }

    def _restore_artifacts(self, snapshot: dict[str, object]) -> None:
        """Restore artifacts and revalidate authorization evidence."""
        verification = snapshot.get('verification_set')
        if not isinstance(verification, dict):
            fail(TypeError, 'verification set artifact required')
        verification_set = self._verification_set_from_dict(verification)
        change = None
        basis = None
        checks: tuple[PreparedCheckEvidence, ...] = ()
        try:
            change_source = snapshot.get('change')
            basis_source = snapshot.get('basis')
            checks_source = snapshot.get('prepared_checks')
            if (
                isinstance(change_source, dict)
                and isinstance(basis_source, dict)
                and isinstance(checks_source, list)
            ):
                change = OpenSpecChangeEvidence(
                    change_id=change_source['change_id'],
                    scope=change_source['scope'],
                    requirement_id=change_source['requirement_id'],
                    revision=change_source['revision'],
                    svc_ids=tuple(change_source['svc_ids']),
                )
                basis = DecisionBasisEvidence(
                    basis_id=basis_source['basis_id'],
                    scope=basis_source['scope'],
                    requirement_id=basis_source['requirement_id'],
                    revision=basis_source['revision'],
                    svc_ids=tuple(basis_source['svc_ids']),
                )
                checks = tuple(
                    self._stored_prepared_check(check) for check in checks_source
                )
                self._validate_prepared_checks(
                    checks,
                    change,
                    verification_set.requirement_revision,
                )
        except (KeyError, TypeError, ValueError):
            change = None
            basis = None
            checks = ()
        self._verification_set = verification_set
        self._change_evidence = change
        self._basis_evidence = basis
        self._prepared_checks = checks
        self._authorization = self._restore_authorization(snapshot.get('authorization'))
        self._restore_native_preparation(snapshot)

    def _restore_authorization(
        self, source: object
    ) -> ImplementationAuthorization | None:
        if not isinstance(source, dict):
            return None
        try:
            restored = self._authorization_from_dict(source)
            if (restored.change, restored.basis, restored.prepared_checks) != (
                self._change_evidence,
                self._basis_evidence,
                self._prepared_checks,
            ):
                return None
            return self._revalidate_authorization(
                restored, self._require_verification_set()
            )
        except (KeyError, TypeError, ValueError):
            return None

    def _restore_native_preparation(self, snapshot: Mapping[str, object]) -> None:
        if _NATIVE_PREPARATION not in snapshot:
            return
        preparation = snapshot[_NATIVE_PREPARATION]
        self._native_preparation = preparation if isinstance(preparation, dict) else {}
        if self._authorization is not None and not self._matches_approved_rule(
            self._require_verification_set(),
        ):
            self._authorization = None

    def _matches_approved_rule(self, verification: GeneratedVerificationSet) -> bool:
        session = self._require_session()
        if not self._has_approved_rule(session):
            return False
        return verification == self._build_verification_set(
            session, (verification.requirement_id, verification.svc_ids)
        )

    @staticmethod
    def _has_approved_rule(session: ClarificationSession) -> bool:
        return (
            session.property_spec.status is PropertyStatus.APPROVED
            and session.current_question is None
            and bool(session.approvals)
        )

    @classmethod
    def _native_verification_reference(
        cls, verification: GeneratedVerificationSet
    ) -> dict[str, object]:
        """Bind the approved meaning without projecting editable CEL into Git."""
        approved_rule = json.dumps(
            cls._verification_set_dict(verification), sort_keys=True
        )
        return {
            **cls._requirement_reference(verification.requirement_revision),
            'verification_sha256': sha256(approved_rule.encode()).hexdigest(),
        }

    @staticmethod
    def _requirement_reference(requirement: RequirementRevision) -> dict[str, object]:
        return {
            'requirement_id': requirement.requirement_id,
            'revision': requirement.revision,
            'svc_ids': list(requirement.svc_ids),
        }

    @staticmethod
    def _requirement_dict(
        requirement: RequirementRevision,
    ) -> dict[str, Any]:
        return {
            'requirement_id': requirement.requirement_id,
            'revision': requirement.revision,
            'description': requirement.description,
            'scope': requirement.scope,
            'required_data': list(requirement.required_data),
            'svc_ids': list(requirement.svc_ids),
            'interpretation': requirement.interpretation,
            'applicability_expression': requirement.applicability_expression,
            'sufficiency_expression': requirement.sufficiency_expression,
            'predicate_expression': requirement.predicate_expression,
        }

    @staticmethod
    def _requirement_from_dict(
        source: dict[str, Any],
    ) -> RequirementRevision:
        return RequirementRevision(
            requirement_id=source['requirement_id'],
            revision=source['revision'],
            description=source['description'],
            scope=source['scope'],
            required_data=tuple(source['required_data']),
            svc_ids=tuple(source['svc_ids']),
            interpretation=source.get('interpretation'),
            applicability_expression=source.get('applicability_expression'),
            sufficiency_expression=source.get('sufficiency_expression'),
            predicate_expression=source.get('predicate_expression'),
        )

    @classmethod
    def _verification_set_dict(
        cls,
        verification_set: GeneratedVerificationSet,
    ) -> dict[str, Any]:
        wrapper = verification_set.wrapper
        return {
            'requirement_id': verification_set.requirement_id,
            'requirement_revision': cls._requirement_dict(
                verification_set.requirement_revision,
            ),
            'revision': verification_set.revision,
            'property': (
                None
                if verification_set.property is None
                else verification_set.property.to_dict()
            ),
            'candidate': (
                None
                if verification_set.candidate is None
                else verification_set.candidate.to_dict()
            ),
            'wrapper': (
                None
                if wrapper is None
                else {
                    'requirement_id': wrapper.requirement_id,
                    'svc_ids': list(wrapper.svc_ids),
                    'generated_set_revision': wrapper.generated_set_revision,
                    'candidate': wrapper.candidate.to_dict(),
                    'supported_observation_shapes': list(
                        wrapper.supported_observation_shapes,
                    ),
                }
            ),
            'svc_ids': list(verification_set.svc_ids),
        }

    @classmethod
    def _verification_set_from_dict(
        cls,
        source: dict[str, Any],
    ) -> GeneratedVerificationSet:
        candidate_source = source.get('candidate')
        candidate = (
            None
            if candidate_source is None
            else OracleCandidate.from_dict(candidate_source)
        )
        wrapper_source = source.get('wrapper')
        wrapper = None
        if isinstance(wrapper_source, dict) and candidate is not None:
            wrapper = AtddVerificationWrapper(
                requirement_id=wrapper_source['requirement_id'],
                svc_ids=tuple(wrapper_source['svc_ids']),
                generated_set_revision=wrapper_source['generated_set_revision'],
                candidate=OracleCandidate.from_dict(wrapper_source['candidate']),
                supported_observation_shapes=tuple(
                    wrapper_source['supported_observation_shapes'],
                ),
            )
        property_source = source.get('property')
        return GeneratedVerificationSet(
            requirement_id=source['requirement_id'],
            requirement_revision=cls._requirement_from_dict(
                source['requirement_revision'],
            ),
            revision=source['revision'],
            property=(
                None if property_source is None else Property.from_dict(property_source)
            ),
            candidate=candidate,
            wrapper=wrapper,
            svc_ids=tuple(source['svc_ids']),
        )

    @staticmethod
    def _authorization_dict(
        authorization: ImplementationAuthorization | None, *, native: bool = False
    ) -> dict[str, Any] | None:
        if authorization is None:
            return None
        return {
            'level': authorization.level,
            'change': {
                'change_id': authorization.change.change_id,
                'scope': authorization.change.scope,
                'requirement_id': authorization.change.requirement_id,
                'revision': authorization.change.revision,
                'svc_ids': list(authorization.change.svc_ids),
            },
            'requirement_revisions': [
                (
                    LocalVerificationService._requirement_reference(revision)
                    if native
                    else LocalVerificationService._requirement_dict(revision)
                )
                for revision in authorization.requirement_revisions
            ],
            'basis': {
                'basis_id': authorization.basis.basis_id,
                'scope': authorization.basis.scope,
                'requirement_id': authorization.basis.requirement_id,
                'revision': authorization.basis.revision,
                'svc_ids': list(authorization.basis.svc_ids),
            },
            'prepared_checks': [
                LocalVerificationService._check_dict(check)
                for check in authorization.prepared_checks
            ],
            'generated_set_revision': authorization.generated_set_revision,
        }

    @classmethod
    def _authorization_from_dict(
        cls,
        source: dict[str, Any],
    ) -> ImplementationAuthorization:
        change_source = source['change']
        basis_source = source['basis']
        change = OpenSpecChangeEvidence(
            change_id=change_source['change_id'],
            scope=change_source['scope'],
            requirement_id=change_source['requirement_id'],
            revision=change_source['revision'],
            svc_ids=tuple(change_source['svc_ids']),
        )
        basis = DecisionBasisEvidence(
            basis_id=basis_source['basis_id'],
            scope=basis_source['scope'],
            requirement_id=basis_source['requirement_id'],
            revision=basis_source['revision'],
            svc_ids=tuple(basis_source['svc_ids']),
        )
        checks = tuple(
            cls._stored_prepared_check(check) for check in source['prepared_checks']
        )
        revisions = tuple(
            cls._requirement_from_dict(revision)
            for revision in source['requirement_revisions']
        )
        return ImplementationAuthorization(
            level=source['level'],
            change=change,
            requirement_revisions=revisions,
            basis=basis,
            prepared_checks=checks,
            generated_set_revision=source['generated_set_revision'],
        )

    @staticmethod
    def _revalidate_authorization(
        authorization: ImplementationAuthorization,
        verification_set: GeneratedVerificationSet,
    ) -> ImplementationAuthorization:
        """Validate restored evidence against the restored verification set."""
        return authorize_implementation(
            change=authorization.change,
            basis=authorization.basis,
            requirement_revisions=authorization.requirement_revisions,
            prepared_checks=authorization.prepared_checks,
            verification_set=verification_set,
        )

    def _require_verification_set(self) -> GeneratedVerificationSet:
        if self._verification_set is None:
            fail(RuntimeError, 'verification set is not open')
        return self._verification_set

    def _restore_or_create_artifacts(self, session: ClarificationSession) -> None:
        """Restore persisted artifacts or create the initial revision."""
        try:
            artifacts = self._store.load_artifacts(session.session_id)
        except KeyError:
            self._verification_set = self._build_verification_set(session)
            self._authorization = self._build_authorization_if_ready(
                session,
                self._verification_set,
            )
            self._restore_managed_artifacts(session)
            return
        if (
            artifacts.get('revision') != session.revision
            and _NATIVE_PREPARATION not in artifacts
        ):
            verification_set = self._build_verification_set(session)
            authorization = self._build_authorization_if_ready(
                session,
                verification_set,
            )
            self._store.save_snapshot(
                session,
                self._artifact_state(verification_set, authorization),
            )
            self._verification_set = verification_set
            self._authorization = authorization
            self._restore_managed_artifacts(session)
            return
        self._restore_artifacts(artifacts)
        commit_id = artifacts.get('workspace_commit_id')
        self._workspace_commit_id = commit_id if isinstance(commit_id, str) else None
        self._restore_managed_artifacts(session)

    def _restore_managed_artifacts(self, session: ClarificationSession) -> None:
        """Restore managed records and fail closed on binding drift."""
        authorization = self._authorization
        self._authorization = None
        self._managed_artifacts = ()
        workspace = isinstance(self._artifact_repository, WorkspaceArtifactRepository)
        if self._workspace_journal.is_pending(session.session_id):
            return
        if self._workspace_commit_id is not None and not workspace:
            return
        try:
            records = self._artifact_repository.load_latest(
                project_id=session.project_id,
                session_id=session.session_id,
            )
        except KeyError:
            return
        self._managed_artifacts = records
        if self._native_preparation is None and any(
            _NATIVE_FILES in record.payload
            for record in records
            if record.kind == 'change'
        ):
            # A missing snapshot cannot turn a native project back into a demo.
            self._native_preparation = {}
        if authorization is not None and self._matches_authorization(
            session,
            records,
            authorization,
        ):
            self._authorization = authorization

    def _matches_authorization(
        self,
        session: ClarificationSession,
        records: tuple[ArtifactRecord, ...],
        authorization: ImplementationAuthorization,
    ) -> bool:
        workspace = isinstance(self._artifact_repository, WorkspaceArtifactRepository)
        projected = self._authorization_dict(
            authorization, native=self._native_preparation is not None
        )
        return (
            bool(records)
            and all(
                record.revision == session.revision
                and record.source_verification_set_revision
                == (authorization.generated_set_revision)
                and (
                    not workspace
                    or (
                        self._workspace_commit_id is not None
                        and record.commit_id == self._workspace_commit_id
                    )
                )
                for record in records
            )
            and any(
                record.kind == 'authorization' and record.payload == projected
                for record in records
            )
            and self._matches_native_preparation(records, workspace=workspace)
        )

    def _matches_native_preparation(
        self,
        records: tuple[ArtifactRecord, ...],
        *,
        workspace: bool,
    ) -> bool:
        preparation = self._native_preparation
        change = next(
            (record.payload for record in records if record.kind == 'change'), {}
        )
        if preparation is None:
            return _NATIVE_PREPARATION not in change and _NATIVE_FILES not in change
        receipt = preparation.get('receipt')
        return (
            workspace
            and bool(preparation.get(_NATIVE_FILES))
            and change.get(_NATIVE_FILES) == preparation[_NATIVE_FILES]
            and isinstance(receipt, Mapping)
            and bool(receipt.get('native_approval'))
            and bool(receipt.get('rule_stamp'))
            and change.get(_NATIVE_PREPARATION) == receipt
            and any(
                record.kind == 'verification'
                and record.payload
                == self._native_verification_reference(self._require_verification_set())
                for record in records
            )
        )

    def _refresh_workspace_binding(self) -> None:
        if self._authorization is None or not isinstance(
            self._artifact_repository,
            WorkspaceArtifactRepository,
        ):
            return
        try:
            self._restore_managed_artifacts(self._require_session())
        except (PersistenceConflictError, RuntimeError):
            # The restore already cleared authorization before reading Git.
            return

    @staticmethod
    def _current_question(snapshot: dict[str, Any]) -> dict[str, Any] | None:
        current_id = snapshot['current_question_id']
        return next(
            (
                question
                for question in snapshot['questions']
                if question['question_id'] == current_id
            ),
            None,
        )

    @staticmethod
    def _check_revision(session: ClarificationSession, expected_revision: int) -> None:
        if expected_revision != session.revision:
            fail(
                PersistenceConflictError,
                'expected revision does not match current revision',
            )

    @staticmethod
    def _question_id(session: ClarificationSession) -> str:
        if session.current_question is None:
            fail(ValueError, 'current question required')
        return session.current_question.question_id

    @staticmethod
    def _last_decision_question_id(session: ClarificationSession) -> str:
        if not session.decisions:
            fail(ValueError, 'decision required')
        return session.decisions[-1].question_id

    def _require_session(self) -> ClarificationSession:
        if self._session is None:
            fail(RuntimeError, 'project is not open')
        return self._session


class _StorageToolError(ToolError):
    def __init__(self) -> None:
        super().__init__('State database operation failed.')


def _translate_sqlalchemy_errors[**Args, Result](
    operation: Callable[Args, Result],
) -> Callable[Args, Result]:
    @wraps(operation)
    def call(*args: Args.args, **kwargs: Args.kwargs) -> Result:
        try:
            return operation(*args, **kwargs)
        except SQLAlchemyError:
            raise _StorageToolError from None

    return call


@Requirements(
    'invariant-clarification:CORE_APP_0004',
    'invariant-clarification:CORE_APP_0004.2',
)
def create_mcp_server(service: LocalVerificationService) -> FastMCP:  # noqa: C901
    """Create one FastMCP server exposing the application operations."""
    mcp = FastMCP('Invariant Clarifier')

    @mcp.tool
    @_translate_sqlalchemy_errors
    def open_project(
        project_id: str = _DEFAULT_PROJECT_ID,
        session_id: str | None = None,
    ) -> StateResponse:
        """Open or create the duplicate-removal project."""
        return service.open_project(project_id, session_id)

    @mcp.tool
    @_translate_sqlalchemy_errors
    def get_state() -> StateResponse:
        """Return the current project state."""
        return service.get_state()

    @mcp.tool
    @_translate_sqlalchemy_errors
    def apply_answer(  # noqa: PLR0913, PLR0917
        answer: str,
        expected_revision: int,
        question_id: str | None = None,
        source: str = 'user',
        basis: str = 'selected observation',
        proposed_candidate: Mapping[str, object] | None = None,
    ) -> StateResponse:
        """Apply a clarification answer through the local service."""
        return service.apply_answer(
            answer,
            expected_revision,
            question_id,
            source=source,
            basis=basis,
            proposed_candidate=proposed_candidate,
        )

    @mcp.tool
    @_translate_sqlalchemy_errors
    def approve_rule(  # noqa: PLR0913, PLR0917
        candidate_id: str,
        expected_revision: int,
        scope: str,
        source: str,
        basis: str,
        question_id: str | None = None,
    ) -> StateResponse:
        """Approve a candidate rule through the local service."""
        return service.approve_rule(
            candidate_id,
            expected_revision,
            scope,
            source,
            basis,
            question_id,
        )

    @mcp.tool
    @_translate_sqlalchemy_errors
    def record_prepared_checks(
        checks: Sequence[Mapping[str, object]],
        change_id: str,
        basis_id: str,
        expected_revision: int | None = None,
    ) -> StateResponse:
        """Record external prepared checks and authorize G2 when all pass."""
        return service.record_prepared_checks(
            checks,
            change_id=change_id,
            basis_id=basis_id,
            expected_revision=expected_revision,
        )

    @mcp.tool
    @_translate_sqlalchemy_errors
    def check_readiness() -> ReadinessResponse:
        """Return current readiness diagnostics."""
        return service.check_readiness()

    return mcp


def run_mcp_server(
    host: str = '127.0.0.1',
    port: int = 8000,
    database_path: str | Path = 'invariant.sqlite3',
    project_root: str | Path | None = None,
) -> None:
    """Run the application MCP server over Streamable HTTP."""
    server = create_mcp_server(
        LocalVerificationService(
            database_path,
            project_root=project_root,
        ),
    )
    server.run(transport='streamable-http', host=host, port=port)
