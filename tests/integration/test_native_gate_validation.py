"""Reject native publications that do not match the approved local evidence."""

from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.integration import native_gate_example as example
from tests.integration import native_gate_fixtures as native_gate
from tests.integration import workspace_fixtures as fixtures
from tests.integration.workspace_expectations import assert_no_authorized_results

from invariant_clarification.domain.errors import PersistenceConflictError
from invariant_clarification.native_preparation.decision_binding import (
    bind_native_decision,
)
from invariant_clarification.native_preparation.receipt import NativeReceiptError

preparation = native_gate.preparation


def test_native_record_requires_opt_in(
    workspace: fixtures.Workspace,
    preparation: native_gate.Preparation,
    tmp_path: Path,
) -> None:
    """Prepared evidence cannot select the native gate on its own."""
    isolated = fixtures.Workspace(workspace.root, tmp_path / 'not-opted-in.sqlite3')
    service = isolated.service()
    approved = fixtures.approve_rule(service)
    with pytest.raises(PersistenceConflictError, match='start native preparation'):
        service.publish_native_preparation(
            preparation.receipt,
            preparation.edits,
            expected_revision=approved.session_revision,
        )
    assert workspace.head == preparation.receipt.scope.base_commit
    assert_no_authorized_results(service.get_state())


def test_native_proof_requires_original_head(
    workspace: fixtures.Workspace,
    preparation: native_gate.Preparation,
) -> None:
    """A different base revision cannot be published using old pytest evidence."""
    workspace.git('commit', '--allow-empty', '--only', '-m', 'chore: advance HEAD')
    advanced = workspace.head
    with pytest.raises(PersistenceConflictError):
        preparation.publish()
    assert workspace.head == advanced
    assert not (workspace.root / example.REQUIREMENTS).exists()
    reopened = workspace.service().open_project()
    assert reopened.session_revision == preparation.approved.session_revision
    assert_no_authorized_results(reopened)


@pytest.mark.parametrize(
    'mutation',
    [
        pytest.param((example.PREDICATE, b'result == [1, 3]', b'true'), id='oracle'),
        pytest.param(
            (example.AUTHORITY.decision_path, b'status: accepted', b'status: proposed'),
            id='decision',
        ),
    ],
)
def test_native_proof_rechecks_prepared_bytes(
    workspace: fixtures.Workspace,
    preparation: native_gate.Preparation,
    mutation: tuple[str, bytes, bytes],
) -> None:
    """Self-consistent file hashes cannot replace the oracle or its acceptance."""
    substituted = _substitute_file_bytes(preparation, mutation)
    with pytest.raises(ValueError, match=r'approved expressions|accepted'):
        substituted.publish()
    assert workspace.head == preparation.receipt.scope.base_commit
    assert not (workspace.root / mutation[0]).exists()


def _substitute_file_bytes(
    preparation: native_gate.Preparation, mutation: tuple[str, bytes, bytes]
) -> native_gate.Preparation:
    path, before, after = mutation
    edits = tuple(
        replace(edit, after=edit.after.replace(before, after))
        if edit.path == path
        else edit
        for edit in preparation.edits
    )
    receipt = replace(
        preparation.receipt,
        validated_files=tuple(
            sorted((edit.path, sha256(edit.after).hexdigest()) for edit in edits),
        ),
    )
    return replace(preparation, receipt=receipt, edits=edits)


def test_native_stamp_must_match_current_rule(
    workspace: fixtures.Workspace,
    preparation: native_gate.Preparation,
) -> None:
    """Even a DEC that agrees with a forged stamp cannot approve a different rule."""
    original = preparation.receipt.scope.rule_stamp
    assert original is not None
    changed = replace(original, sha256='0' * len(original.sha256))
    substituted = _substitute_file_bytes(
        preparation,
        (
            example.AUTHORITY.decision_path,
            original.sha256.encode(),
            changed.sha256.encode(),
        ),
    )
    scope = replace(substituted.receipt.scope, rule_stamp=changed)
    receipt = replace(
        substituted.receipt,
        scope=scope,
        approval=bind_native_decision(
            scope.decision_id,
            scope.change_id,
            example.BINDING,
            example.AUTHORITY,
            {edit.path: edit.after for edit in substituted.edits},
            rule_stamp=changed,
        ),
    )
    with pytest.raises(NativeReceiptError, match='current rule'):
        replace(substituted, receipt=receipt).publish()
    assert workspace.head == preparation.receipt.scope.base_commit


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
def test_native_opt_in_disables_demo_on_reopen(workspace: fixtures.Workspace) -> None:
    """Keep the chosen native gate across restarts even before native proof exists."""
    service = workspace.service()
    demo = fixtures.submit_check(
        service, fixtures.approve_rule(service), fixtures.FIRST_CHECK
    )
    assert demo.readiness.ready
    head = workspace.head
    native = service.start_native_preparation(expected_revision=demo.session_revision)
    assert_no_authorized_results(native)
    fresh = workspace.service()
    assert_no_authorized_results(fresh.open_project())
    with pytest.raises(PersistenceConflictError, match='cannot use demo checks'):
        fixtures.submit_check(fresh, native, fixtures.FIRST_CHECK)
    assert workspace.head == head
