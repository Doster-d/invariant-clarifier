"""Encode, publish, and verify exact managed projection files."""

import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from invariant_clarification.domain.errors import PersistenceConflictError, fail
from invariant_clarification.persistence._artifact_records import (
    ArtifactRecord,
    artifact_content,
)
from invariant_clarification.persistence.workspace._native_artifacts import (
    PROJECTION_DIRECTORY,
)

POINTER_PATH = f'{PROJECTION_DIRECTORY.as_posix()}/current.json'


@dataclass(frozen=True, slots=True)
class ProjectionCommit:
    """Git commit that exactly accounts for the projected revision."""

    commit_id: str
    parent: str
    paths: tuple[str, ...]


class ManagedProjections:
    """Keep the worktree and committed managed projection trees consistent."""

    def __init__(
        self,
        project_root: Path,
        git: Callable[..., str],
        git_bytes: Callable[..., bytes],
        replace_file: Callable[..., None],
    ) -> None:
        """Use the repository's existing Git and atomic replacement operations."""
        self._root = project_root
        self._git = git
        self._git_bytes = git_bytes
        self._replace_file = replace_file

    def assert_owned(self, relative_path: str) -> None:
        """Reject links within the managed subtree before touching a path."""
        current = self._root / relative_path
        while current != self._root:
            if current.is_symlink():
                fail(PersistenceConflictError, 'managed workspace path is a symlink')
            current = current.parent

    def write(self, relative_path: str, encoded: bytes) -> None:
        """Publish exact bytes, creating immutable revision files exclusively."""
        self.assert_owned(relative_path)
        target = self._root / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        self._replace_file(target, encoded, create=relative_path != POINTER_PATH)

    def restore(
        self, written: Mapping[str, bytes], prior_pointer: bytes | None
    ) -> None:
        """Roll back only writes still holding the bytes this attempt installed."""
        for path, encoded in written.items():
            self.assert_owned(path)
            target = self._root / path
            if target.is_file() and target.read_bytes() == encoded:
                if path == POINTER_PATH and prior_pointer is not None:
                    self._replace_file(target, prior_pointer)
                else:
                    target.unlink()

    def assert_staged(self, projections: Mapping[str, bytes]) -> None:
        """Require exact managed bytes in the index before a native commit."""
        for path, encoded in projections.items():
            if self._git_bytes('show', f':{path}') != encoded:
                fail(PersistenceConflictError, 'staged projection content mismatch')

    def verify_commit(
        self,
        projections: Mapping[str, bytes],
        native_paths: Iterable[str],
    ) -> ProjectionCommit:
        """Prove that the current projection tree came from one exact write."""
        for path, encoded in projections.items():
            self.assert_owned(path)
            target = self._root / path
            if not target.is_file() or target.read_bytes() != encoded:
                fail(PersistenceConflictError, 'managed projection content mismatch')
        commit_id = self._git('log', '-1', '--format=%H', '--', POINTER_PATH)
        if not commit_id:
            fail(PersistenceConflictError, 'managed projection commit missing')
        commit = ProjectionCommit(
            commit_id,
            _commit_parent(self._git, commit_id),
            tuple(sorted((*projections, *native_paths))),
        )
        self._assert_committed(commit, projections)
        return commit

    def _assert_committed(
        self,
        commit: ProjectionCommit,
        projections: Mapping[str, bytes],
    ) -> None:
        names = self._git_bytes(
            'diff',
            '--name-only',
            '--no-renames',
            '-z',
            commit.parent,
            commit.commit_id,
            '--',
        )
        changed = {
            path.decode('utf-8', errors='surrogateescape')
            for path in names.split(b'\x00')
            if path
        }
        if changed != set(commit.paths):
            fail(PersistenceConflictError, 'managed commit paths differ from revision')
        if self._git(
            'diff',
            '--name-only',
            commit.commit_id,
            'HEAD',
            '--',
            PROJECTION_DIRECTORY.as_posix(),
        ):
            fail(PersistenceConflictError, 'committed managed tree changed')
        for path, encoded in projections.items():
            if self._git_bytes('show', f'{commit.commit_id}:{path}') != encoded:
                fail(PersistenceConflictError, 'committed projection content mismatch')


def _commit_parent(git: Callable[..., str], commit_id: str) -> str:
    parents = git('show', '--no-patch', '--format=%P', commit_id).split()
    if len(parents) != 1:
        fail(PersistenceConflictError, 'managed commit must have one parent')
    return parents[0]


def expected_projections(records: Sequence[ArtifactRecord]) -> dict[str, bytes]:
    """Encode stable revision files and their mutable current pointer."""
    projections: dict[str, bytes] = {}
    artifact_paths: dict[str, str] = {}
    for record in records:
        path = _record_path(record)
        projections[path] = _json_content(artifact_content(record))
        artifact_paths[record.kind] = path
    first = records[0]
    projections[POINTER_PATH] = _json_content(
        {
            'project_id': first.project_id,
            'session_id': first.session_id,
            'revision': first.revision,
            'source_verification_set_revision': first.source_verification_set_revision,
            'artifacts': artifact_paths,
        },
    )
    return projections


def _record_path(record: ArtifactRecord) -> str:
    return (
        PROJECTION_DIRECTORY
        / 'revisions'
        / str(record.revision)
        / f'{record.kind}.json'
    ).as_posix()


def _json_content(payload: Mapping[str, object]) -> bytes:
    formatted = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True)
    return f'{formatted}\n'.encode()
