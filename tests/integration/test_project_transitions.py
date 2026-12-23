"""Exercise failed and restored project transitions across public boundaries."""

from dataclasses import replace
from pathlib import Path

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from sqlalchemy.exc import IntegrityError
from tests.integration import workspace_fixtures as fixtures

from invariant_clarification import (
    CandidateStatus,
    ClarificationSession,
    duplicate_removal_session,
)
from invariant_clarification.domain.errors import (
    PersistenceConflictError,
    ProjectStateError,
)
from invariant_clarification.persistence.sqlite import SessionStore
from invariant_clarification.reqstool_binding import (
    ReqstoolBinding,
    ReqstoolBindingError,
)
from invariant_clarification.service import LocalVerificationService

_DATABASE = 'session.sqlite3'


class TestProjectBinding:
    """Only a successful open can bind a service to a project and session."""

    def test_failed_first_open_does_not_bind_service(self, tmp_path: Path) -> None:
        """An aborted initial snapshot must neither expose nor reserve its project."""
        database = tmp_path / 'projects.sqlite3'
        service = LocalVerificationService(database)
        SessionStore(database).save(duplicate_removal_session()[0])
        with (
            fixtures.reject_sqlite_write(
                database, 'INSERT ON project_artifact_revisions'
            ),
            pytest.raises(IntegrityError, match=fixtures.SQLITE_FAILURE),
        ):
            service.open_project('failed')
        with pytest.raises(RuntimeError, match='not open'):
            service.get_state()
        opened = service.open_project('next', 'independent')
        assert opened.current_question is not None
        assert opened.current_question.question_id == 'independent:q:1'
        assert (
            LocalVerificationService(database).open_project('next', 'independent')
            == opened
        )

    @SVCs('invariant-clarification:SVC_CORE_APP_0003.2')  # noqa: WPS226
    def test_restart_rejects_another_project(self, tmp_path: Path) -> None:
        """A wrong project must not prevent reopening the stored session."""
        database = tmp_path / _DATABASE
        opened = LocalVerificationService(database).open_project()
        restarted = LocalVerificationService(database)
        with pytest.raises(ProjectStateError):
            restarted.open_project('other', session_id=opened.session_id)
        assert restarted.open_project() == opened

    @SVCs(
        'invariant-clarification:SVC_CORE_0005',
        'invariant-clarification:SVC_CORE_APP_0002.3',
        'invariant-clarification:SVC_CORE_APP_0003.2',  # noqa: WPS226
    )
    def test_active_proposal_survives_restart(self, tmp_path: Path) -> None:
        """A caller supplies an interpretation, not a lifecycle decision."""
        database = tmp_path / _DATABASE
        service = LocalVerificationService(database)
        opened = service.open_project()
        proposal = opened.candidates[0].model_dump(mode='json', exclude={'status'})
        proposal.update(candidate_id='C3', predicate_expression='result == [3, 2, 1]')
        service.apply_answer(
            'propose', opened.session_revision, proposed_candidate=proposal
        )
        restored = LocalVerificationService(database).open_project()
        assert restored.decisions[-1].proposed_candidate_id == 'C3'
        assert any(
            entry.candidate_id == 'C3'
            and entry.status is CandidateStatus.ACTIVE
            and entry.predicate_expression == proposal['predicate_expression']
            for entry in restored.candidates
        )

    @SVCs('invariant-clarification:SVC_CORE_APP_0002.3')
    def test_resolution_closes_the_question(self, tmp_path: Path) -> None:
        """Refuse approval before a decision and another answer after resolution."""
        service = LocalVerificationService(tmp_path / _DATABASE)
        opened = service.open_project()
        with pytest.raises(ValueError, match='decision required'):
            service.approve_rule(
                'C2',
                opened.session_revision,
                scope=opened.property_spec.scope,
                source='user',
                basis='no answer yet',
            )
        answered = service.apply_answer('accept', opened.session_revision)
        with pytest.raises(ValueError, match='current question required'):
            service.apply_answer('reject', answered.session_revision)
        assert service.open_project() == answered

    def test_native_mode_requires_approval(self, workspace: fixtures.Workspace) -> None:
        """Check consent before resolving any external requirement."""
        service = workspace.service()
        opened = service.open_project()
        incomplete = ReqstoolBinding('example:REQ', '1.0', 'Example', ())
        with pytest.raises(ValueError, match='approved rule'):
            service.start_native_preparation(expected_revision=opened.session_revision)
        with pytest.raises(ValueError, match='approved rule'):
            service.native_verification_set(incomplete)
        assert service.get_state() == opened

        approved = fixtures.approve_rule(service)
        with pytest.raises(ReqstoolBindingError, match='qualified native requirement'):
            service.native_verification_set(incomplete)
        assert service.get_state() == approved

    @SVCs(
        'invariant-clarification:SVC_CORE_APP_0001.3',
        'invariant-clarification:SVC_CORE_APP_0003.2',  # noqa: WPS226
    )
    def test_native_workspace_binding(self, workspace: fixtures.Workspace) -> None:
        """Only a workspace can switch modes; retries reuse the same revision."""
        service = workspace.service()
        approved = fixtures.approve_rule(service)
        local = LocalVerificationService(workspace.database)
        assert local.open_project() == approved
        with pytest.raises(PersistenceConflictError, match='project root'):
            local.start_native_preparation(expected_revision=approved.session_revision)

        awaiting = service.start_native_preparation(
            expected_revision=approved.session_revision
        )
        assert awaiting.readiness.evidence_mode == 'native'
        assert not awaiting.readiness.ready
        repeated = service.start_native_preparation(
            expected_revision=awaiting.session_revision
        )
        assert workspace.service().open_project() == repeated == awaiting


@SVCs('invariant-clarification:SVC_CORE_APP_0004.1')
def test_blank_target_cannot_select_question(tmp_path: Path) -> None:
    """An empty target must not fall through to the current or last decision."""
    service = LocalVerificationService(tmp_path / _DATABASE)
    opened = service.open_project()
    with pytest.raises(ValueError, match='question'):
        service.apply_answer('accept', opened.session_revision, '')
    answered = service.apply_answer('accept', opened.session_revision)
    with pytest.raises(ValueError, match='question'):
        service.approve_rule(
            'C2',
            answered.session_revision,
            scope='one list operation',
            source='user',
            basis='explicit target required',
            question_id='',
        )
    assert service.get_state() == answered


@SVCs('invariant-clarification:SVC_CORE_APP_0004.1')
def test_checks_must_match_the_observed_revision(tmp_path: Path) -> None:
    """A second submission from an old screen cannot overwrite an accepted check."""
    service = LocalVerificationService(tmp_path / _DATABASE)
    approved = fixtures.approve_rule(service)
    accepted = fixtures.submit_check(service, approved, fixtures.FIRST_CHECK)
    with pytest.raises(PersistenceConflictError, match='expected revision'):
        fixtures.submit_check(service, approved, fixtures.NEXT_CHECK, passed=False)
    assert service.get_state() == accepted


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
def test_id_mapping_is_not_check_evidence(tmp_path: Path) -> None:
    """The keys of an untrusted mapping must not stand in for the required list."""
    service = LocalVerificationService(tmp_path / _DATABASE)
    approved = fixtures.approve_rule(service)
    requirement = approved.verification_set.requirement_revision
    with pytest.raises(TypeError, match='svc_ids'):
        service.record_prepared_checks(
            [
                {
                    'check_id': fixtures.FIRST_CHECK,
                    'change_id': fixtures.CHANGE_ID,
                    'scope': requirement.scope,
                    'requirement_id': requirement.requirement_id,
                    'revision': requirement.revision,
                    'svc_ids': dict.fromkeys(requirement.svc_ids),
                    'passed': True,
                }
            ],
            change_id=fixtures.CHANGE_ID,
            basis_id=fixtures.BASIS_ID,
            expected_revision=approved.session_revision,
        )
    assert service.get_state() == approved


def _custom_session() -> ClarificationSession:
    example, _ = duplicate_removal_session()
    excluded = tuple(
        replace(candidate, status=CandidateStatus.EXCLUDED)
        for candidate in example.candidates
    )
    survivor = replace(
        example.candidates[0],
        candidate_id='custom',
        predicate_expression='result == input',
    )
    return ClarificationSession(
        project_id=example.project_id,
        session_id=example.session_id,
        property_spec=example.property_spec,
        candidates=(*excluded, survivor),
    )


@SVCs('invariant-clarification:SVC_CORE_APP_0003.2')  # noqa: WPS226
def test_rebuild_uses_the_only_survivor(tmp_path: Path) -> None:
    """A custom survivor must take precedence over excluded demo candidates."""
    database = tmp_path / _DATABASE
    SessionStore(database).save(_custom_session())
    restored = LocalVerificationService(database).open_project()
    selected = restored.verification_set.candidate
    assert selected is not None
    assert selected.predicate_expression == 'result == input'
    assert restored.authorization is None


def test_unavailable_git_requires_reopening(workspace: fixtures.Workspace) -> None:
    """Recover access without silently reauthorizing a failed workspace read."""
    service = workspace.service()
    authorized = fixtures.submit_check(
        service, fixtures.approve_rule(service), fixtures.FIRST_CHECK
    )
    moved = workspace.root.with_name('offline')
    workspace.root.rename(moved)
    blocked = service.get_state()
    moved.rename(workspace.root)
    assert 'workspace_unavailable' in {
        entry.code for entry in blocked.readiness.diagnostics
    }
    assert blocked.session_revision == authorized.session_revision
    assert service.get_state().authorization is None
    assert service.open_project().authorization == authorized.authorization
