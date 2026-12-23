"""Exercise native G2 through external pytest, Git and SQLite restart."""

from dataclasses import asdict, replace

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.integration import native_gate_example as example
from tests.integration import native_gate_fixtures as native_gate
from tests.integration import workspace_fixtures as fixtures
from tests.integration.workspace_expectations import (
    assert_managed_revision,
    assert_no_authorized_results,
    assert_unrelated_work_preserved,
)
from tests.integration.workspace_git import git_bytes

from invariant_clarification.domain.errors import PersistenceConflictError
from invariant_clarification.native_preparation.receipt import NativeReceiptError
from invariant_clarification.service import LocalVerificationService, artifacts, models

preparation = native_gate.preparation
reqstool_preparation = native_gate.reqstool_preparation


def _assert_native_authorization(
    reopened: models.StateResponse, approved: models.StateResponse
) -> None:
    verification = reopened.verification_set
    assert (
        verification.requirement_id,
        verification.svc_ids,
        verification.revision,
    ) == (
        example.REQUIREMENT_ID,
        [example.SVC_ID, example.UNIQUE_SVC_ID],
        approved.verification_set.revision,
    )
    authorization = reopened.authorization
    assert authorization is not None
    assert (
        reopened.readiness.ready,
        reopened.readiness.evidence_mode,
        authorization.evidence_mode,
    ) == (True, 'native', 'native')
    assert (
        authorization.level,
        authorization.change.change_id,
        authorization.basis.basis_id,
    ) == (
        'G2',
        example.CHANGE_ID,
        example.DECISION_ID,
    )
    assert [
        (check.check_id, check.passed, getattr(check, 'expected_mismatch', False))
        for check in authorization.prepared_checks
    ] == [(example.NODE_ID, False, True), (example.UNIQUE_NODE_ID, True, False)]


def _assert_commit_references(
    workspace: fixtures.Workspace,
    reopened: models.StateResponse,
    commit: str,
    edits: tuple[artifacts.NativeArtifactEdit, ...],
) -> None:
    change = next(
        record for record in reopened.artifact_results if record.kind == 'change'
    )
    assert_managed_revision(
        reopened, reopened.session_revision, commit, workspace.changed_paths(commit)
    )
    native_paths = {edit.path for edit in edits}
    written = {edit.path for edit in edits if edit.before != edit.after}
    assert native_paths.intersection(change.changed_paths) == written
    assert change.payload['native_files_format'] == 'sha256-v1'
    _assert_public_native_revisions(change.payload['native_preparation'])
    for path in change.changed_paths:
        if path.startswith('.invariant-clarification/'):
            blob = git_bytes(workspace.root, 'show', f'{commit}:{path}')
            assert b'predicate_expression' not in blob
            assert b'result == [1, 3]' not in blob


def _assert_public_native_revisions(receipt: object) -> None:
    assert isinstance(receipt, dict)
    assert (
        receipt['requirement_id'],
        receipt['requirement_revision'],
        receipt['svc_revisions'],
    ) == (
        example.REQUIREMENT_ID,
        '2.10.3',
        {example.SVC_ID: '1.0.4', example.UNIQUE_SVC_ID: '3.2.1'},
    )
    assert receipt['checks'] == [
        {
            'svc_id': example.SVC_ID,
            'node_id': example.NODE_ID,
            'outcome': 'expected_mismatch',
        },
        {
            'svc_id': example.UNIQUE_SVC_ID,
            'node_id': example.UNIQUE_NODE_ID,
            'outcome': 'passed',
        },
    ]
    approval = receipt['native_approval']
    assert isinstance(approval, dict)
    assert (approval['qa_id'], approval['decision_version'], approval['paths']) == (
        example.QA_ID,
        '1.0.0',
        asdict(example.AUTHORITY),
    )


def _assert_native_restart(
    workspace: fixtures.Workspace,
    preparation: native_gate.Preparation,
) -> None:
    authorized = preparation.publish()
    _assert_native_authorization(authorized, preparation.approved)
    commit = workspace.head
    assert (
        workspace.git('show', '-s', '--format=%P', commit)
        == preparation.receipt.scope.base_commit
    )
    for edit in preparation.edits:
        published = git_bytes(workspace.root, 'show', f'{commit}:{edit.path}')
        assert published == edit.after
    assert_unrelated_work_preserved(workspace)
    reopened = workspace.service().open_project()
    assert workspace.head == commit
    assert (
        reopened.authorization,
        reopened.session_revision,
        reopened.verification_set,
        reopened.artifact_results,
    ) == (
        authorized.authorization,
        preparation.approved.session_revision + 1,
        authorized.verification_set,
        authorized.artifact_results,
    )
    _assert_native_authorization(reopened, preparation.approved)
    _assert_commit_references(workspace, reopened, commit, preparation.edits)
    assert_no_authorized_results(
        LocalVerificationService(workspace.database).open_project()
    )


@SVCs(
    'invariant-clarification:SVC_CORE_APP_0001.4',
    'invariant-clarification:SVC_CORE_APP_0003',
    'invariant-clarification:SVC_CORE_APP_0003.2',
    'invariant-clarification:SVC_CORE_APP_0003.3',
)
def test_native_red_survives_restart(
    workspace: fixtures.Workspace,
    preparation: native_gate.Preparation,
) -> None:
    """Restore both native outcomes without treating the expected mismatch as a pass."""
    _assert_native_restart(workspace, preparation)


@SVCs(
    'invariant-clarification:SVC_CORE_APP_0001.4',
    'invariant-clarification:SVC_CORE_APP_0003',
    'invariant-clarification:SVC_CORE_APP_0003.2',
    'invariant-clarification:SVC_CORE_APP_0003.3',
)
def test_native_reqstool_export_survives_restart(
    workspace: fixtures.Workspace, reqstool_preparation: native_gate.Preparation
) -> None:
    """Restore G2 with the requirement and both SVCs from the exported sources."""
    _assert_native_restart(workspace, reqstool_preparation)


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
def test_stale_native_proof_is_rejected(
    workspace: fixtures.Workspace,
    preparation: native_gate.Preparation,
) -> None:
    """Reject wrong revisions, bytes, or incomplete checks before publication."""
    receipt, edits = preparation.receipt, preparation.edits
    record = preparation.service.publish_native_preparation
    revision = preparation.approved.session_revision
    with pytest.raises(PersistenceConflictError):
        record(receipt, edits, expected_revision=revision - 1)
    with pytest.raises(NativeReceiptError, match='incomplete or blocked cases'):
        record(
            replace(receipt, checks=receipt.checks[:1]),
            edits,
            expected_revision=revision,
        )
    for unacceptable in (
        replace(receipt, scope=replace(receipt.scope, verification_revision=0)),
        replace(receipt, scope=replace(receipt.scope, session_id='other-session')),
        replace(receipt, checks=()),
        replace(receipt, approval=None),
        replace(receipt, scope=replace(receipt.scope, rule_stamp=None)),
    ):
        with pytest.raises(NativeReceiptError):
            record(unacceptable, edits, expected_revision=revision)
    with pytest.raises(NativeReceiptError):
        record(
            receipt,
            (replace(edits[0], after=b'not validated'), *edits[1:]),
            expected_revision=revision,
        )
    with pytest.raises(PersistenceConflictError):
        record(receipt, (), expected_revision=revision)
    assert workspace.head == receipt.scope.base_commit
    assert not (workspace.root / example.REQUIREMENTS).exists()
    assert_no_authorized_results(workspace.service().open_project())
