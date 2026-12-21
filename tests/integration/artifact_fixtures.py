"""Shared fixture data for artifact persistence and native workspace tests."""

from collections.abc import Callable, Mapping, Sequence
from functools import partial

import pytest
from tests.integration.workspace_fixtures import (
    NOTES_FILE,
    STAGED_NOTES,
    WORKTREE_NOTES,
    Workspace,
)
from tests.integration.workspace_git import git_bytes
from tests.unit.fixtures import make_candidates, make_property, make_session

from invariant_clarification.domain.errors import PersistenceConflictError
from invariant_clarification.persistence.sqlite import (
    SessionStore,
    WorkspaceWriteJournal,
)
from invariant_clarification.persistence.workspace._publication import (
    WorkspacePublication,
)
from invariant_clarification.service import artifacts as adapter
from invariant_clarification.service.artifacts import (
    NativeArtifactEdit,
    native_file_metadata,
)

SOURCE_REVISION = 7
NATIVE_PATH = 'reqstool/requirements[local].yml'
_SIBLING = 'reqstool/requirementsl.yml'
NEW_NATIVE_PATH = 'openspec/specs/new/spec.md'
NATIVE_BEFORE = b'private baseline\n'
NATIVE_AFTER = b'private replacement\xff\r\n'
NEW_NATIVE_BYTES = b'private native spec\n'
CHANGE_PROJECTION = '.invariant-clarification/artifacts/revisions/1/change.json'
END_OPTIONS = '--'

reject_publication = partial(pytest.fail, 'rejected edit reached publication')


def artifact_payload(kind: str, artifact_id: str) -> dict[str, object]:
    """Build a committed artifact with its identifier in the payload."""
    return {
        'kind': kind,
        'artifact_id': artifact_id,
        'status': 'committed',
        'payload': {'id': artifact_id},
    }


@pytest.fixture
def native_workspace(workspace: Workspace) -> Workspace:
    """Commit a native baseline and leave a pathspec lookalike modified."""
    (workspace.root / 'reqstool').mkdir()
    (workspace.root / NATIVE_PATH).write_bytes(NATIVE_BEFORE)
    (workspace.root / _SIBLING).write_bytes(b'sibling baseline\n')
    workspace.git('add', END_OPTIONS, 'reqstool')
    workspace.git(
        'commit', '--quiet', '-m', 'fixture: native baseline', END_OPTIONS, 'reqstool'
    )
    (workspace.root / _SIBLING).write_bytes(b'unrelated local work\n')
    SessionStore(workspace.database).save(
        make_session(make_property(), make_candidates())
    )
    return workspace


def apply_native_revision(
    workspace: Workspace,
    edits: Sequence[NativeArtifactEdit],
    *,
    before_publication: Callable[[], object] | None = None,
    change_payload: Mapping[str, object] | None = None,
    approved_edits: Sequence[NativeArtifactEdit] | None = None,
) -> tuple[adapter.ArtifactRecord, ...]:
    """Reserve a real intent and apply its native edits to the disposable repository."""
    session = make_session(make_property(), make_candidates())
    journal = WorkspaceWriteJournal(workspace.database)
    try:
        files: Mapping[str, object] = native_file_metadata(approved_edits or edits)
    except PersistenceConflictError:
        # Invalid edit fixtures still enter the adapter with a real reserved intent.
        files = {}
    intent = journal.begin(
        session,
        {'native_preparation': {'native_files': files}},
        source_revision=session.revision,
        base=(0, workspace.head),
    )
    assert intent.operation_id is not None
    claim = partial(journal.start_publication, session.session_id, intent.operation_id)

    return adapter.WorkspaceArtifactRepository(
        workspace.root,
        sqlite_path=workspace.database,
    ).apply_revision(
        project_id=session.project_id,
        session_id=session.session_id,
        revision=1,
        expected_revision=0,
        source_verification_set_revision=1,
        artifacts={
            'change': {
                'artifact_id': 'change-1',
                'status': 'prepared',
                'payload': change_payload or {},
            },
        },
        publication=WorkspacePublication(
            intent,
            partial(_publish, claim, before_publication),
            partial(journal.bind_commit, session.session_id, intent.operation_id),
        ),
        native_edits=edits,
    )


def _publish(
    claim: Callable[[], None],
    observe: Callable[[], object] | None,
) -> None:
    if observe is not None:
        observe()
    claim()


def git_file(workspace: Workspace, selector: str) -> bytes:
    """Read exact bytes from a Git commit or the index."""
    return git_bytes(workspace.root, 'show', selector)


def assert_unrelated_kept(workspace: Workspace) -> None:
    """Require both unrelated index and worktree contents to remain untouched."""
    assert workspace.git('diff', '--cached', '--name-only') == NOTES_FILE
    assert git_file(workspace, f':{NOTES_FILE}') == STAGED_NOTES
    assert (workspace.root / NOTES_FILE).read_bytes() == WORKTREE_NOTES
    assert (workspace.root / _SIBLING).read_bytes() == b'unrelated local work\n'


def load_latest(workspace: Workspace) -> tuple[adapter.ArtifactRecord, ...]:
    """Read the fixture session's latest revision through a fresh Git adapter."""
    session = make_session(make_property(), make_candidates())
    return adapter.WorkspaceArtifactRepository(
        workspace.root,
        sqlite_path=workspace.database,
    ).load_latest(project_id=session.project_id, session_id=session.session_id)
