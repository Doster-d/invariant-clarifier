"""Exercise overlapping publication against a real Git workspace and SQLite store."""

from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from threading import Event
from typing import override

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.integration import workspace_fixtures as fixtures
from tests.integration.workspace_expectations import (
    MANAGED_KINDS,
    assert_g2,
    assert_managed_revision,
    assert_no_authorized_results,
    assert_unrelated_work_preserved,
)

from invariant_clarification.domain.errors import (
    PersistenceConflictError,
    WorkspaceReconciliationError,
)
from invariant_clarification.persistence.workspace import _git, _publication
from invariant_clarification.service import (
    LocalVerificationService,
    StateResponse,
    artifacts,
)

_EVENT_TIMEOUT = 10
_AFTER_CLAIM = 'after_claim'


class _PausedRepository(artifacts.WorkspaceArtifactRepository):
    """Suspend one service without replacing the real Git or SQLite operations."""

    def __init__(
        self,
        workspace: fixtures.Workspace,
        checkpoint: str,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        super().__init__(workspace.root, sqlite_path=workspace.database)
        self.client = LocalVerificationService(workspace.database, self)
        self.reached = Event()
        self.release = Event()
        self._checkpoint = checkpoint
        self._workspace = workspace
        self._pause_at_git_command(monkeypatch)

    def publish_during(self, approved: StateResponse, operation: str) -> None:
        """Run one external workspace edit while publication is paused."""
        with ThreadPoolExecutor(max_workers=1) as pool, ExitStack() as release_gate:
            release_gate.callback(self.release.set)
            publishing = pool.submit(
                fixtures.submit_check, self.client, approved, fixtures.FIRST_CHECK
            )
            assert self.reached.wait(_EVENT_TIMEOUT), 'writer missed checkpoint'
            self._operator_change(operation)
            self.release.set()
            publishing.result(timeout=_EVENT_TIMEOUT)

    def _pause_at_git_command(self, monkeypatch: pytest.MonkeyPatch) -> None:
        git_text = _git.WorkspaceGit.text

        def pause_text(  # noqa: WPS430 - fixture-local checkpoint
            git: _git.WorkspaceGit,
            *arguments: str,
            exact: bool = False,
            allow_missing: bool = False,
            reflog_action: str | None = None,
        ) -> str:
            if git is self._git and arguments[0] == self._checkpoint:
                self._pause()
            return git_text(
                git,
                *arguments,
                exact=exact,
                allow_missing=allow_missing,
                reflog_action=reflog_action,
            )

        monkeypatch.setattr(_git.WorkspaceGit, 'text', pause_text)

    @override
    def _claim_publication(
        self,
        publication: _publication.WorkspacePublication | None,
        edits: Sequence[artifacts.NativeArtifactEdit],
    ) -> None:
        super()._claim_publication(publication, edits)
        if self._checkpoint == _AFTER_CLAIM:
            self._pause()

    def _pause(self) -> None:
        self.reached.set()
        assert self.release.wait(_EVENT_TIMEOUT), f'not released at {self._checkpoint}'

    def _operator_change(self, operation: str) -> None:
        if operation == 'write':
            pointer = self._workspace.root / fixtures.POINTER_PATH
            target = pointer.with_name('operator.json')
            target.parent.mkdir(parents=True)
            target.write_text('operator draft\n')
        else:
            self._workspace.git(
                'commit', '--allow-empty', '--only', '-m', 'concurrent commit'
            )


def _contend(
    winner: _PausedRepository,
    contender: _PausedRepository,
    previous: StateResponse,
    conflict: str,
) -> StateResponse:
    with ThreadPoolExecutor(max_workers=2) as writers:
        competing = writers.submit(
            fixtures.submit_check, contender.client, previous, fixtures.NEXT_CHECK
        )
        with ExitStack() as release_gates:
            release_gates.callback(winner.release.set)
            release_gates.callback(contender.release.set)
            # Both requests must enter preflight before the winner writes. Start
            # the contender first so it reserves the very intent the winner claims.
            assert contender.reached.wait(_EVENT_TIMEOUT), 'contender missed preflight'
            publishing = writers.submit(
                fixtures.submit_check, winner.client, previous, fixtures.NEXT_CHECK
            )
            assert winner.reached.wait(_EVENT_TIMEOUT), 'winner missed publication'
            contender.release.set()
            with pytest.raises(PersistenceConflictError, match=conflict):
                competing.result(timeout=_EVENT_TIMEOUT)
            rejected = contender.client.get_state()
            assert rejected.session_revision == previous.session_revision
            assert_no_authorized_results(rejected)
        return publishing.result(timeout=_EVENT_TIMEOUT)


@pytest.mark.parametrize(
    ('checkpoint', 'conflict'),
    [
        pytest.param(
            _AFTER_CLAIM, 'publication is already claimed', id='claim-conflict'
        ),
        pytest.param(
            'commit', 'immutable artifact projection exists', id='preflight-conflict'
        ),
    ],
)
@SVCs(
    'invariant-clarification:SVC_CORE_APP_0003',
    'invariant-clarification:SVC_CORE_APP_0003.3',
)
def test_contender_cannot_release_active_claim(
    workspace: fixtures.Workspace,
    checkpoint: str,
    conflict: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only the claimant advances the durable revision and grants G2."""
    winner = _PausedRepository(workspace, checkpoint, monkeypatch)
    contender = _PausedRepository(workspace, 'check-ignore', monkeypatch)
    baseline = workspace.service()
    previous = fixtures.submit_check(
        baseline, fixtures.approve_rule(baseline), fixtures.FIRST_CHECK
    )
    winner.client.open_project()
    contender.client.open_project()
    base = workspace.head

    _assert_single_publication(
        workspace, base, previous, _contend(winner, contender, previous, conflict)
    )
    assert_no_authorized_results(contender.client.get_state())
    assert_unrelated_work_preserved(workspace)


def _assert_single_publication(
    workspace: fixtures.Workspace,
    base: str,
    previous: StateResponse,
    published: StateResponse,
) -> None:
    commit = workspace.head
    assert workspace.git('rev-list', f'{base}..{commit}') == commit
    assert workspace.git('show', '--no-patch', '--format=%P', commit) == base
    revision = previous.session_revision + 1
    projection = fixtures.POINTER_PATH.parent / 'revisions' / str(revision)
    paths = [
        fixtures.POINTER_PATH.as_posix(),
        *((projection / f'{kind}.json').as_posix() for kind in MANAGED_KINDS),
    ]
    assert workspace.changed_paths(commit) == paths
    for state in (published, workspace.service().open_project()):
        assert state.session_revision == revision
        assert_g2(state, fixtures.NEXT_CHECK)
        assert_managed_revision(state, revision, commit, paths)


class TestOperatorContention:
    """Keep operator edits separate from a concurrent managed write."""

    def test_preflight_head_advance(
        self, workspace: fixtures.Workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Reject the stale base before claiming, then publish from the new HEAD."""
        writer = _PausedRepository(workspace, 'check-ignore', monkeypatch)
        approved = fixtures.approve_rule(writer.client)
        with pytest.raises(PersistenceConflictError, match='HEAD changed'):
            writer.publish_during(approved, 'advance')

        new_base = workspace.head
        assert not (workspace.root / fixtures.POINTER_PATH).exists()
        fresh = workspace.service()
        assert_no_authorized_results(fresh.open_project())
        assert_g2(
            fixtures.submit_check(fresh, approved, fixtures.NEXT_CHECK),
            fixtures.NEXT_CHECK,
        )
        assert workspace.git('rev-parse', 'HEAD^') == new_base
        assert_unrelated_work_preserved(workspace)

    @pytest.mark.parametrize('operation', ['write', 'advance'])
    def test_rollback_after_claim(
        self,
        workspace: fixtures.Workspace,
        operation: str,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Do not clear evidence or overwrite an operator's managed work."""
        writer = _PausedRepository(workspace, _AFTER_CLAIM, monkeypatch)
        approved = fixtures.approve_rule(writer.client)
        base = workspace.head
        with pytest.raises(WorkspaceReconciliationError) as error:
            writer.publish_during(approved, operation)

        assert isinstance(error.value.__cause__, PersistenceConflictError)
        assert 'managed workspace changed unexpectedly' in str(error.value.__cause__)
        self._assert_preserved(workspace, operation, base)
        assert_no_authorized_results(workspace.service().open_project())
        assert_unrelated_work_preserved(workspace)

    def _assert_preserved(
        self, workspace: fixtures.Workspace, operation: str, base: str
    ) -> None:
        pointer = workspace.root / fixtures.POINTER_PATH
        if operation == 'write':
            assert not pointer.exists()
            assert pointer.with_name('operator.json').read_text() == 'operator draft\n'
            assert workspace.head == base
        else:
            assert workspace.git('rev-parse', 'HEAD^') == base
            assert pointer.is_file()
