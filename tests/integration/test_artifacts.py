"""Verify managed artifact revision persistence and G2 gating."""

# flake8: noqa: WPS110, WPS118, WPS210, WPS226, WPS420
from pathlib import Path

import pytest

from invariant_clarification.domain.errors import PersistenceConflictError
from invariant_clarification.service import LocalVerificationService
from invariant_clarification.service.artifacts import (
    ArtifactRecord,
    SQLiteArtifactRepository,
)

_SOURCE_REVISION = 7
_ARTIFACT_FAILURE = 'artifact operation failed'


def _artifact(kind: str, artifact_id: str) -> dict[str, object]:
    return {
        'kind': kind,
        'artifact_id': artifact_id,
        'status': 'committed',
        'payload': {'id': artifact_id},
    }


def test_artifact_revision_records_named_ids_and_source_binding(
    tmp_path: Path,
) -> None:
    """Store each named artifact with its project and verification binding."""
    repository = SQLiteArtifactRepository(tmp_path / 'artifacts.sqlite3')

    records = repository.apply_revision(
        project_id='project-1',
        session_id='session-1',
        revision=1,
        expected_revision=0,
        source_verification_set_revision=_SOURCE_REVISION,
        artifacts={
            'requirement': _artifact('requirement', 'REQ-1'),
            'verification': _artifact('verification', 'VER-1'),
        },
    )

    assert {record.artifact_id for record in records} == {'REQ-1', 'VER-1'}
    assert all(record.project_id == 'project-1' for record in records)
    assert all(record.session_id == 'session-1' for record in records)
    assert all(
        record.source_verification_set_revision == _SOURCE_REVISION
        for record in records
    )
    assert {record.revision_id for record in records} == {
        'REQ-1:1',
        'VER-1:1',
    }


def test_artifact_revision_rejects_stale_and_conflicting_reapplication(
    tmp_path: Path,
) -> None:
    """Reject stale writes but accept an identical immutable retry."""
    repository = SQLiteArtifactRepository(tmp_path / 'artifacts.sqlite3')
    artifacts = {'requirement': _artifact('requirement', 'REQ-1')}
    stored = repository.apply_revision(
        project_id='project-1',
        session_id='session-1',
        revision=1,
        expected_revision=0,
        source_verification_set_revision=_SOURCE_REVISION,
        artifacts=artifacts,
    )

    assert (
        repository.apply_revision(
            project_id='project-1',
            session_id='session-1',
            revision=1,
            expected_revision=0,
            source_verification_set_revision=_SOURCE_REVISION,
            artifacts=artifacts,
        )
        == stored
    )
    with pytest.raises(PersistenceConflictError):
        repository.apply_revision(
            project_id='project-1',
            session_id='session-1',
            revision=2,
            expected_revision=0,
            source_verification_set_revision=8,
            artifacts=artifacts,
        )
    with pytest.raises(PersistenceConflictError):
        repository.apply_revision(
            project_id='project-1',
            session_id='session-1',
            revision=1,
            expected_revision=0,
            source_verification_set_revision=_SOURCE_REVISION,
            artifacts={
                'requirement': _artifact('requirement', 'REQ-1-different'),
            },
        )


def test_service_restores_managed_artifacts_after_restart(tmp_path: Path) -> None:
    """Reload named G2 artifact revisions from SQLite after restart."""
    database = tmp_path / 'service.sqlite3'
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
    restarted = LocalVerificationService(database).open_project()

    assert {result.kind for result in restarted.artifact_results} >= {
        'requirement',
        'verification',
        'change',
        'decision',
        'authorization',
    }
    assert restarted.artifact_results == authorized.artifact_results


class _FailingArtifactRepository:
    """Reject managed artifact application to prove G2 remains blocked."""

    def apply_revision(self, **kwargs: object) -> tuple[ArtifactRecord, ...]:
        del kwargs
        raise RuntimeError(_ARTIFACT_FAILURE)

    def load_latest(self, **kwargs: object) -> tuple[ArtifactRecord, ...]:
        del kwargs
        return ()


def test_g2_requires_successful_artifact_operation(tmp_path: Path) -> None:
    """Do not persist authorization when managed artifacts cannot apply."""
    service = LocalVerificationService(
        tmp_path / 'service.sqlite3',
        artifact_repository=_FailingArtifactRepository(),
    )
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
    assert approved.authorization is None
    requirement = approved.verification_set
    with pytest.raises(RuntimeError, match='artifact operation failed'):
        service.record_prepared_checks(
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

    assert service.get_state().authorization is None
