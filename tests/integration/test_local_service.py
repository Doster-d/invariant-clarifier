"""Verify the local service owns durable clarification state."""

# flake8: noqa: WPS118, WPS210, WPS218, WPS226
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs

from invariant_clarification.domain.enums import ClarificationAnswer
from invariant_clarification.domain.errors import PersistenceConflictError
from invariant_clarification.persistence.sqlite import SessionStore
from invariant_clarification.service import LocalVerificationService


@SVCs('invariant-clarification:SVC_CORE_APP_0004.1')
def test_service_restores_mutated_session_after_restart(tmp_path: Path) -> None:  # noqa: WPS118, WPS210, WPS218
    """Restore the latest state and revisions after a service restart."""
    database = tmp_path / 'service.sqlite3'
    service = LocalVerificationService(database)
    initial = service.open_project()
    question_id = initial.current_question.question_id

    answered = service.apply_answer(
        answer='accept',
        expected_revision=initial.session_revision,
        question_id=question_id,
    )
    assert answered.session_revision == initial.session_revision + 1
    assert answered.decisions[0].answer == 'accept'

    restarted = LocalVerificationService(database)
    restored = restarted.open_project()

    assert restored.session_revision == answered.session_revision
    assert restored.candidates == answered.candidates
    assert restored.decisions == answered.decisions
    assert restored.current_question is None


def test_state_response_uses_typed_nested_models(tmp_path: Path) -> None:
    """Expose validated nested response records rather than raw mappings."""
    service = LocalVerificationService(tmp_path / 'service.sqlite3')

    state = service.open_project()

    assert state.property_spec.revision == 1
    assert state.candidates[0].candidate_id
    assert state.current_question is not None
    assert state.current_question.question_id


@SVCs('invariant-clarification:SVC_CORE_APP_0005')
def test_service_completes_and_restores_traceable_g2_flow(
    tmp_path: Path,
) -> None:  # noqa: WPS118, WPS210, WPS218
    """Complete clarification, authorization, and artifact restoration."""
    database = tmp_path / 'service.sqlite3'
    service = LocalVerificationService(database)

    opened = service.open_project()
    assert opened.verification_set.requirement_id == 'CORE_APP_0001'
    assert opened.verification_set.svc_ids == ['SVC_CORE_APP_0001']
    assert opened.verification_set.candidate is not None
    assert opened.verification_set.candidate.predicate_expression != 'true'
    assert opened.artifact_results[0].status == 'blocked'

    question_id = opened.current_question.question_id
    answered = service.apply_answer(
        answer='accept',
        expected_revision=opened.session_revision,
        question_id=question_id,
    )
    approved = service.approve_rule(
        candidate_id='C2',
        expected_revision=answered.session_revision,
        scope='one list operation',
        source='user',
        basis='selected duplicate-removal interpretation',
        question_id=question_id,
    )

    assert not approved.readiness.ready
    assert approved.authorization is None
    assert not any(
        artifact.kind == 'g2_authorization' for artifact in approved.artifact_results
    )
    assert any(
        diagnostic.code == 'g2_not_authorized'
        for diagnostic in approved.readiness.diagnostics
    )

    requirement = approved.verification_set
    recorded = service.record_prepared_checks(
        [
            {
                'check_id': 'check-1',
                'change_id': 'change-1',
                'scope': requirement.property.scope,
                'requirement_id': requirement.requirement_id,
                'revision': requirement.revision,
                'svc_ids': requirement.svc_ids,
                'passed': True,
            },
        ],
        expected_revision=approved.session_revision,
        change_id='change-1',
        basis_id='basis-1',
    )

    assert recorded.readiness.ready
    assert recorded.authorization is not None
    assert recorded.authorization.level == 'G2'
    assert recorded.authorization.change.change_id == 'change-1'
    assert recorded.authorization.basis.basis_id == 'basis-1'
    assert recorded.authorization.prepared_checks[0].passed is True
    assert (
        'expected_mismatch'
        not in recorded.authorization.prepared_checks[0].model_dump()
    )
    assert recorded.authorization.requirement_revisions[0].revision == (
        recorded.verification_set.revision
    )
    assert recorded.artifact_results[0].status == 'ready'
    assert {artifact.kind for artifact in recorded.artifact_results} >= {
        'verification_set_revision',
        'requirement',
        'verification',
        'change',
        'decision',
        'authorization',
    }

    restarted = LocalVerificationService(database)
    restored = restarted.open_project()
    assert restored.verification_set == recorded.verification_set
    assert restored.authorization == recorded.authorization
    assert restored.artifact_results == recorded.artifact_results

    _rewrite_top_level_check(database, recorded.session_id, recorded.session_revision)
    disagreement = LocalVerificationService(database).open_project()
    assert not disagreement.readiness.ready
    assert disagreement.authorization is None


def _rewrite_top_level_check(database: Path, session_id: str, revision: int) -> None:
    with closing(sqlite3.connect(database)) as connection, connection:
        row = connection.execute(
            'SELECT snapshot FROM project_artifact_revisions '
            'WHERE session_id = ? AND revision = ?',
            (session_id, revision),
        ).fetchone()
        snapshot = json.loads(row[0])
        snapshot['prepared_checks'][0]['passed'] = False
        connection.execute(
            'UPDATE project_artifact_revisions SET snapshot = ? '
            'WHERE session_id = ? AND revision = ?',
            (json.dumps(snapshot), session_id, revision),
        )


@pytest.mark.parametrize('claim', [{}, {'expected_mismatch': True}])
def test_failed_prepared_check_does_not_authorize(
    tmp_path: Path,
    claim: dict[str, bool],
) -> None:
    """Keep G2 blocked when a demo caller submits a failed check."""
    database = tmp_path / 'failed-check.sqlite3'
    service = LocalVerificationService(database)
    opened = service.open_project()
    question_id = opened.current_question.question_id
    answered = service.apply_answer('accept', opened.session_revision, question_id)
    approved = service.approve_rule(
        'C2',
        answered.session_revision,
        'one list operation',
        'user',
        'selected duplicate-removal interpretation',
        question_id,
    )
    requirement = approved.verification_set

    blocked = service.record_prepared_checks(
        [
            {
                'check_id': 'check-failed',
                'change_id': 'change-1',
                'scope': requirement.property.scope,
                'requirement_id': requirement.requirement_id,
                'revision': requirement.revision,
                'svc_ids': requirement.svc_ids,
                'passed': False,
                **claim,
            },
        ],
        change_id='change-1',
        basis_id='basis-1',
        expected_revision=approved.session_revision,
    )

    assert blocked.authorization is None
    assert not blocked.readiness.ready
    assert any(
        diagnostic.code == 'g2_not_authorized'
        for diagnostic in blocked.readiness.diagnostics
    )
    assert not any(
        artifact.kind == 'g2_authorization' for artifact in blocked.artifact_results
    )
    restored = LocalVerificationService(database).open_project()
    assert restored.authorization is None


@SVCs('invariant-clarification:SVC_CORE_APP_0004.1')
def test_service_exposes_revision_conflict_for_rule_approval(
    tmp_path: Path,
) -> None:
    """Reject stale approval without changing artifact revisions."""
    service = LocalVerificationService(tmp_path / 'service.sqlite3')
    opened = service.open_project()
    question_id = opened.current_question.question_id
    answered = service.apply_answer(
        answer='accept',
        expected_revision=opened.session_revision,
        question_id=question_id,
    )

    with pytest.raises(PersistenceConflictError):
        service.approve_rule(
            candidate_id='C2',
            expected_revision=answered.session_revision - 1,
            scope='one list operation',
            source='user',
            basis='selected duplicate-removal interpretation',
            question_id=question_id,
        )

    current = service.get_state()
    assert current.session_revision == answered.session_revision
    assert current.authorization is None


@SVCs('invariant-clarification:SVC_CORE_APP_0004.1')
def test_mutation_requires_expected_revision(tmp_path: Path) -> None:
    """Reject a stale client mutation without changing state."""
    service = LocalVerificationService(tmp_path / 'service.sqlite3')
    state = service.open_project()

    with pytest.raises(PersistenceConflictError):
        service.apply_answer(
            answer='accept',
            expected_revision=state.session_revision - 1,
            question_id=state.current_question.question_id,
        )

    assert service.get_state().session_revision == state.session_revision


@SVCs('invariant-clarification:SVC_CORE_APP_0004.1')
def test_stale_service_keeps_memory_after_atomic_conflict(tmp_path: Path) -> None:
    """Keep a stale service unchanged when persistence rejects its snapshot."""
    database = tmp_path / 'service.sqlite3'
    first = LocalVerificationService(database)
    second = LocalVerificationService(database)
    first_state = first.open_project()
    second_state = second.open_project()
    question_id = first_state.current_question.question_id

    first.apply_answer('accept', first_state.session_revision, question_id)
    before = second.get_state()

    with pytest.raises(PersistenceConflictError):
        second.apply_answer('reject', second_state.session_revision, question_id)

    assert second.get_state() == before
    persisted = LocalVerificationService(database).open_project()
    assert persisted.decisions[0].answer == 'accept'


@SVCs('invariant-clarification:SVC_CORE_APP_0004.1')
def test_restart_rebuilds_artifacts_when_revision_is_stale(tmp_path: Path) -> None:
    """Rebuild artifacts when a session snapshot advances alone."""
    database = tmp_path / 'service.sqlite3'
    service = LocalVerificationService(database)
    opened = service.open_project()
    store = SessionStore(database)
    session = store.load(opened.session_id)
    question_id = session.current_question.question_id
    session.apply_answer(question_id, ClarificationAnswer.ACCEPT)
    store.save(session)

    restored = LocalVerificationService(database).open_project()

    assert restored.session_revision == session.revision
    assert restored.artifact_revision == session.revision


@SVCs('invariant-clarification:SVC_CORE_APP_0005')
def test_service_proposes_candidate_and_restores_g2_artifacts(
    tmp_path: Path,
) -> None:
    """Persist a proposed candidate through approval and restart."""
    database = tmp_path / 'service.sqlite3'
    service = LocalVerificationService(database)
    opened = service.open_project()
    question_id = opened.current_question.question_id
    proposed_candidate = {
        'candidate_id': 'C3',
        'interpretation': 'Return sorted unique values',
        'property_revision': 1,
        'scope': 'one list operation',
        'required_data': ['input', 'result'],
        'applicability_expression': 'true',
        'sufficiency_expression': 'true',
        'predicate_expression': 'result == [1, 2, 3]',
        'status': 'active',
    }

    proposed = service.apply_answer(
        'propose',
        opened.session_revision,
        question_id,
        proposed_candidate=proposed_candidate,
    )
    approved = service.approve_rule(
        'C3',
        proposed.session_revision,
        'one list operation',
        'user',
        'proposed duplicate-removal interpretation',
        question_id,
    )

    assert any(candidate.candidate_id == 'C3' for candidate in approved.candidates)
    assert approved.authorization is None
    requirement = approved.verification_set
    authorized = service.record_prepared_checks(
        [
            {
                'check_id': 'check-1',
                'change_id': 'change-1',
                'scope': requirement.property.scope,
                'requirement_id': requirement.requirement_id,
                'revision': requirement.revision,
                'svc_ids': requirement.svc_ids,
                'passed': True,
            },
        ],
        change_id='change-1',
        basis_id='basis-1',
        expected_revision=approved.session_revision,
    )
    assert authorized.readiness.ready
    assert authorized.artifact_revision == authorized.session_revision
    restored = LocalVerificationService(database).open_project()
    assert restored.authorization == authorized.authorization
    assert restored.artifact_revision == restored.session_revision
