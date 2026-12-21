"""Setup and fault injection for disposable workspace integration tests."""

import json
import sqlite3
from collections.abc import Generator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

import pytest
from sqlalchemy.exc import IntegrityError
from tests.integration.workspace_git import git_text

from invariant_clarification.service import LocalVerificationService
from invariant_clarification.service.models import StateResponse

BASIS_ID = 'basis-1'
CHANGE_ID = 'change-1'
FIRST_CHECK = 'check-1'
NEXT_CHECK = 'check-2'
NOTES_FILE = 'notes.txt'
STAGED_NOTES = b'staged \n\n'
WORKTREE_NOTES = b'unstaged\r\n'
POINTER_PATH = Path('.invariant-clarification/artifacts/current.json')
SQLITE_FAILURE = 'injected SQLite write failure'


@dataclass(frozen=True, slots=True)
class Workspace:
    """The disposable repository and its separate SQLite database."""

    root: Path
    database: Path

    @property
    def head(self) -> str:
        """Read the current commit ID."""
        return self.git('rev-parse', 'HEAD')

    def service(self) -> LocalVerificationService:
        """Start a service against this workspace and database."""
        return LocalVerificationService(self.database, project_root=self.root)

    def git(self, *arguments: str) -> str:
        """Use this fixture's worktree even if a test changes the current directory."""
        return git_text(self.root, *arguments)

    def changed_paths(self, commit: str) -> list[str]:
        """Read the paths recorded in a Git commit."""
        return self.git('show', '--format=', '--name-only', commit).splitlines()


@dataclass(frozen=True, slots=True)
class InterruptedWrite:
    """An active service with a Git commit whose SQLite write failed."""

    service: LocalVerificationService
    previous: StateResponse
    commit: str


def approve_rule(service: LocalVerificationService) -> StateResponse:
    """Approve the duplicate-removal rule without submitting checks."""
    opened = service.open_project()
    question = opened.current_question
    assert question is not None
    answered = service.apply_answer('accept', opened.session_revision)
    return service.approve_rule(
        'C2',
        answered.session_revision,
        scope='one list operation',
        source='user',
        basis='selected duplicate-removal interpretation',
        question_id=question.question_id,
    )


def submit_check(
    service: LocalVerificationService,
    source: StateResponse,
    *check_ids: str,
    passed: bool = True,
    basis_id: str = BASIS_ID,
) -> StateResponse:
    """Submit evidence linked to the supplied approved requirement."""
    requirement = source.verification_set
    assert requirement.property is not None
    return service.record_prepared_checks(
        [
            {
                'check_id': identifier,
                'change_id': CHANGE_ID,
                'scope': requirement.property.scope,
                'requirement_id': requirement.requirement_id,
                'revision': requirement.revision,
                'svc_ids': requirement.svc_ids,
                'passed': passed,
            }
            for identifier in check_ids
        ],
        change_id=CHANGE_ID,
        basis_id=basis_id,
        expected_revision=source.session_revision,
    )


@contextmanager
def reject_sqlite_write(database: Path, statement: str) -> Generator[None]:
    """Abort the specified SQLite write until the context exits."""
    with closing(sqlite3.connect(database)) as connection:
        connection.execute(
            f'CREATE TRIGGER fail_write BEFORE {statement} '
            f"BEGIN SELECT RAISE(ABORT, '{SQLITE_FAILURE}'); END",
        )
        try:
            yield
        finally:
            connection.execute('DROP TRIGGER fail_write')


def interrupt_post_commit_write(workspace: Workspace, table: str) -> InterruptedWrite:
    """Commit a second check in Git but fail its SQLite insert."""
    service = workspace.service()
    previous = submit_check(service, approve_rule(service), FIRST_CHECK)
    assert previous.readiness.ready
    previous_head = workspace.head
    with (
        reject_sqlite_write(workspace.database, f'INSERT ON {table}'),
        pytest.raises(IntegrityError, match=SQLITE_FAILURE),
    ):
        submit_check(service, previous, NEXT_CHECK)
    pending_head = workspace.head
    assert pending_head != previous_head
    return InterruptedWrite(service, previous, pending_head)


def replace_latest_evidence(
    database: Path, previous: StateResponse, latest: StateResponse
) -> None:
    """Save older check evidence into the latest disposable SQLite snapshot."""
    with closing(sqlite3.connect(database)) as connection, connection:
        rows = connection.execute(
            'SELECT snapshot FROM project_artifact_revisions '
            'WHERE session_id = ? AND revision IN (?, ?) ORDER BY revision',
            (latest.session_id, previous.session_revision, latest.session_revision),
        ).fetchall()
        before, after = (json.loads(row[0]) for row in rows)
        for key in ('authorization', 'prepared_checks'):
            after[key] = before[key]
        connection.execute(
            'UPDATE project_artifact_revisions SET snapshot = ? '
            'WHERE session_id = ? AND revision = ?',
            (json.dumps(after), latest.session_id, latest.session_revision),
        )
