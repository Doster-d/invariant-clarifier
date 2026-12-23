"""Exercise incomplete acknowledgments after real SQLite and workspace writes."""

from collections.abc import Sequence
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Unpack, cast, override

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from sqlalchemy import Connection
from tests.integration import workspace_expectations, workspace_fixtures

from invariant_clarification.domain.errors import (
    PersistenceConflictError,
    WorkspaceReconciliationError,
)
from invariant_clarification.persistence.workspace._publication import (
    WorkspacePublication,
)
from invariant_clarification.service import LocalVerificationService, artifacts


class _InvalidPublication(artifacts.SQLiteArtifactRepository):
    """Write all five records but return an invalid acknowledgment."""

    def __init__(self, database: Path, defect: str) -> None:
        super().__init__(database)
        self._defect = defect

    @override
    def apply_in_transaction(
        self, connection: Connection, **fields: Unpack[artifacts.RevisionWrite]
    ) -> tuple[artifacts.ArtifactRecord, ...]:
        records = super().apply_in_transaction(connection, **fields)
        if self._defect == 'partial':
            return records[:-1]
        if self._defect in {'native_files', 'native_preparation'}:
            return tuple(
                replace(row, payload={**row.payload, self._defect: {}})
                if row.kind == 'change'
                else row
                for row in records
            )
        first = records[0]
        # A dynamically typed adapter can return 1.0 instead of the integer 1.
        if self._defect == 'revision':
            invalid = replace(first, revision=cast(int, float(first.revision)))
        else:
            revision = Decimal(first.source_verification_set_revision)
            invalid = replace(
                first, source_verification_set_revision=cast(int, revision)
            )
        return (invalid, *records[1:])


@pytest.mark.parametrize(
    'defect',
    ['partial', 'revision', 'source-revision', 'native_files', 'native_preparation'],
)
@SVCs('invariant-clarification:SVC_CORE_APP_0003.2')
def test_invalid_receipt_aborts_write(tmp_path: Path, defect: str) -> None:
    """Roll back the new snapshot and its records on a malformed reply."""
    database = tmp_path / 'service.sqlite3'
    repository = _InvalidPublication(database, defect)
    service = LocalVerificationService(database, repository)
    approved = workspace_fixtures.approve_rule(service)
    with pytest.raises(PersistenceConflictError, match='invalid local artifact'):
        workspace_fixtures.submit_check(
            service, approved, workspace_fixtures.FIRST_CHECK
        )

    assert service.get_state() == approved
    assert LocalVerificationService(database).open_project() == approved
    with pytest.raises(KeyError, match='unknown managed artifact revision'):
        repository.load_latest(
            project_id=approved.project_id, session_id=approved.session_id
        )


class _IncompleteReceipt(artifacts.WorkspaceArtifactRepository):
    """Simulate a truncated adapter reply after the commit is already durable."""

    def __init__(self, workspace: workspace_fixtures.Workspace, count: int) -> None:
        super().__init__(workspace.root, sqlite_path=workspace.database)
        self._count = count

    @override
    def apply_revision(
        self,
        *,
        publication: WorkspacePublication | None = None,
        native_edits: Sequence[artifacts.NativeArtifactEdit] | None = None,
        **fields: Unpack[artifacts.RevisionWrite],
    ) -> tuple[artifacts.ArtifactRecord, ...]:
        records = super().apply_revision(
            publication=publication, native_edits=native_edits, **fields
        )
        return records[: self._count]


@pytest.mark.parametrize('count', [0, 1], ids=['no-receipt', 'partial-receipt'])
def test_retry_reuses_unconfirmed_commit(
    workspace: workspace_fixtures.Workspace, count: int
) -> None:
    """Retain the pending operation without repeating a successful Git commit."""
    service = LocalVerificationService(
        workspace.database, _IncompleteReceipt(workspace, count)
    )
    approved = workspace_fixtures.approve_rule(service)
    parent = workspace.head
    with pytest.raises(WorkspaceReconciliationError):
        workspace_fixtures.submit_check(
            service, approved, workspace_fixtures.FIRST_CHECK
        )
    commit = workspace.head
    assert commit != parent
    workspace_expectations.assert_no_authorized_results(service.get_state())

    service = workspace.service()
    workspace_expectations.assert_no_authorized_results(service.open_project())
    recovered = workspace_fixtures.submit_check(
        service, approved, workspace_fixtures.FIRST_CHECK
    )
    workspace_expectations.assert_g2(recovered, workspace_fixtures.FIRST_CHECK)
    workspace_expectations.assert_managed_revision(
        recovered,
        approved.session_revision + 1,
        commit,
        workspace.changed_paths(commit),
    )
    assert workspace.head == commit
    assert workspace.service().open_project() == recovered
