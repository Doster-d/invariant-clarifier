"""Exercise native publication preflight and exact retries across Git and SQLite."""

import subprocess
from dataclasses import replace
from functools import partial, partialmethod
from pathlib import Path

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from sqlalchemy.exc import IntegrityError
from tests.integration import native_gate_example as example
from tests.integration import native_gate_fixtures as native_gate
from tests.integration import workspace_fixtures as fixtures
from tests.integration.workspace_expectations import (
    assert_g2,
    assert_managed_revision,
    assert_no_authorized_results,
    assert_unrelated_work_preserved,
)

from invariant_clarification.domain.errors import PersistenceConflictError

preparation = native_gate.preparation


@pytest.mark.parametrize('failure', ['baseline', 'permissions', 'git-read'])
def test_native_preflight_releases_its_intent(
    workspace: fixtures.Workspace,
    preparation: native_gate.Preparation,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    """A rejected baseline must not reserve the approved session revision."""
    with monkeypatch.context() as faults:
        _reject_preflight(workspace, preparation, faults, failure)
    assert workspace.head == preparation.receipt.scope.base_commit
    assert not (workspace.root / preparation.edits[0].path).exists()
    reopened = workspace.service()
    previous = reopened.open_project()
    assert previous.session_revision == preparation.approved.session_revision
    assert_no_authorized_results(previous)
    published = reopened.publish_native_preparation(
        preparation.receipt,
        preparation.edits,
        expected_revision=previous.session_revision,
    )
    assert published.readiness.ready
    assert_unrelated_work_preserved(workspace)


def _reject_preflight(
    workspace: fixtures.Workspace,
    preparation: native_gate.Preparation,
    faults: pytest.MonkeyPatch,
    failure: str,
) -> None:
    mistaken = replace(preparation.edits[0], before=b'not in the original commit')
    attempted = (mistaken, *preparation.edits[1:])
    exception, diagnostic = PersistenceConflictError, 'native artifact baseline'
    if failure == 'permissions':
        exception, diagnostic = PermissionError, 'cannot read approved file'
        faults.setattr(
            Path,
            'read_bytes',
            partialmethod(
                _deny_native_read,
                Path.read_bytes,
                workspace.root / mistaken.path,
                diagnostic,
            ),
        )
    elif failure == 'git-read':
        exception, diagnostic = RuntimeError, 'Git workspace operation failed'
        blob_id = workspace.git('rev-parse', f'HEAD:{example.CASE_PATH}')
        faults.setattr(
            subprocess,
            'Popen',
            partial(
                _deny_git_blob_read, subprocess.Popen, ('cat-file', 'blob', blob_id)
            ),
        )
        # Reach the tracked case blob before the conflicting new-file baseline.
        attempted = (*preparation.edits[1:], mistaken)
    with pytest.raises(exception, match=diagnostic):
        replace(preparation, edits=attempted).publish()


def _deny_native_read(path: Path, read_bytes, target: Path, diagnostic: str) -> bytes:
    if path == target:
        raise PermissionError(diagnostic)
    return read_bytes(path)


def _deny_git_blob_read(
    start: type[subprocess.Popen],
    command: tuple[str, ...],
    argv: list[str],
    **kwargs,
) -> subprocess.Popen[bytes] | subprocess.Popen[str]:
    arguments = tuple(argv[-3:])
    if argv[0] == 'git' and arguments == command:
        raise OSError
    return start(argv, **kwargs)


@SVCs('invariant-clarification:SVC_CORE_APP_0003.3b')
def test_native_retry_requires_exact_intent(
    workspace: fixtures.Workspace,
    preparation: native_gate.Preparation,
) -> None:
    """Recover post-commit SQLite failure without reinterpreting edits or decisions."""
    with (
        fixtures.reject_sqlite_write(
            workspace.database, 'INSERT ON project_artifact_revisions'
        ),
        pytest.raises(IntegrityError, match=fixtures.SQLITE_FAILURE),
    ):
        preparation.publish()
    commit = workspace.head
    assert commit != preparation.receipt.scope.base_commit
    fresh = workspace.service()
    assert_no_authorized_results(fresh.open_project())
    retry = replace(preparation, service=fresh)
    _assert_alternate_intents_rejected(retry, commit)
    assert workspace.head == commit
    assert_no_authorized_results(fresh.get_state())
    recovered = retry.publish()
    assert_g2(recovered, example.NODE_ID, example.UNIQUE_NODE_ID)
    assert_managed_revision(
        recovered,
        preparation.approved.session_revision + 1,
        commit,
        workspace.changed_paths(commit),
    )
    assert workspace.head == commit
    reopened = workspace.service().open_project()
    assert (reopened.authorization, reopened.artifact_results) == (
        recovered.authorization,
        recovered.artifact_results,
    )


def _assert_alternate_intents_rejected(
    preparation: native_gate.Preparation, commit: str
) -> None:
    receipt, edits = preparation.receipt, preparation.edits
    changed_baseline = (
        replace(edits[0], before=b'other baseline'),
        *edits[1:],
    )
    for replay, replay_edits in (
        (replace(receipt, scope=replace(receipt.scope, base_commit=commit)), edits),
        (
            replace(
                receipt,
                requirement=replace(
                    receipt.requirement, description='Different native wording.'
                ),
            ),
            edits,
        ),
        (receipt, changed_baseline),
    ):
        with pytest.raises(PersistenceConflictError):
            replace(preparation, receipt=replay, edits=replay_edits).publish()
