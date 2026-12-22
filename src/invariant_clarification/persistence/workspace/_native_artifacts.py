"""Bind trusted native file edits to exact local workspace and Git bytes."""

from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path, PurePosixPath
from stat import S_IMODE, S_ISDIR, S_ISREG
from typing import Protocol, TypedDict, TypeGuard

from invariant_clarification.domain.errors import PersistenceConflictError, fail

PROJECTION_DIRECTORY = Path('.invariant-clarification') / 'artifacts'
_REGULAR_MODES = (b'100644', b'100755')
_SHA256_HEX_LENGTH = 64
_GIT_POLICY = ('.gitattributes', '.gitconfig', '.gitignore', '.gitmodules')

type _GitEntry = tuple[bytes, bytes]


@dataclass(frozen=True, slots=True)
class NativeArtifactEdit:
    """Trusted observed and desired bytes; equal values bind read-only evidence."""

    path: str
    before: bytes | None
    after: bytes


class NativeFileDigests(TypedDict):
    """Commit-bound evidence without a second copy of native contents."""

    before_sha256: str | None
    after_sha256: str


def native_file_metadata(
    edits: Sequence[NativeArtifactEdit],
) -> dict[str, NativeFileDigests]:
    """Describe a native edit sequence for the change artifact and write intent."""
    metadata: dict[str, NativeFileDigests] = {}
    for edit in edits:
        if not isinstance(edit, NativeArtifactEdit):
            fail(PersistenceConflictError, 'trusted native artifact edits required')
        _assert_native_path(edit.path)
        if edit.path in metadata:
            fail(PersistenceConflictError, 'duplicate native artifact edit path')
        metadata[edit.path] = _edit_digests(edit)
    _assert_edit_scope(metadata)
    return metadata


def _edit_digests(edit: NativeArtifactEdit) -> NativeFileDigests:
    if not isinstance(edit.after, bytes):
        fail(PersistenceConflictError, 'native artifact edit bytes required')
    if edit.before is not None and not isinstance(edit.before, bytes):
        fail(PersistenceConflictError, 'native artifact edit bytes required')
    after = sha256(edit.after).hexdigest()
    return NativeFileDigests(
        before_sha256=after if edit.before == edit.after else _digest(edit.before),
        after_sha256=after,
    )


def read_native_file_metadata(raw: object) -> dict[str, NativeFileDigests]:
    """Read and validate the metadata of a stored native operation."""
    if not isinstance(raw, Mapping):
        fail(PersistenceConflictError, 'invalid stored native file metadata')
    metadata: dict[str, NativeFileDigests] = {}
    for path, digests in raw.items():
        if not isinstance(path, str) or not isinstance(digests, Mapping):
            fail(PersistenceConflictError, 'invalid stored native file metadata')
        _assert_native_path(path)
        before = digests.get('before_sha256')
        after = digests.get('after_sha256')
        if (
            digests.keys() != {'before_sha256', 'after_sha256'}
            or not _is_sha256(after)
            or (before is not None and not _is_sha256(before))
        ):
            fail(PersistenceConflictError, 'invalid stored native file digests')
        metadata[path] = NativeFileDigests(before_sha256=before, after_sha256=after)
    _assert_edit_scope(metadata)
    return metadata


def _digest(encoded: bytes | None) -> str | None:
    return None if encoded is None else sha256(encoded).hexdigest()


def _is_sha256(digest: object) -> TypeGuard[str]:
    return (
        isinstance(digest, str)
        and len(digest) == _SHA256_HEX_LENGTH
        and all(digit in '0123456789abcdef' for digit in digest)
    )


def _assert_native_path(path: str) -> None:
    parts = path.split('/') if isinstance(path, str) else ()
    has_invalid_part = any(part in ('', '.', '..') for part in parts)
    if not parts or has_invalid_part or '\x00' in path or '\\' in path:
        fail(PersistenceConflictError, 'canonical relative POSIX native path required')
    try:
        path.encode('utf-8')
    except UnicodeEncodeError:
        fail(PersistenceConflictError, 'native paths must be valid UTF-8')
    folded = tuple(part.casefold() for part in parts)
    managed = PROJECTION_DIRECTORY.parts
    common_depth = min(len(folded), len(managed))
    if '.git' in folded or folded[:common_depth] == managed[:common_depth]:
        fail(PersistenceConflictError, 'native edit path overlaps workspace metadata')
    if any(part in _GIT_POLICY for part in folded):
        fail(PersistenceConflictError, 'native edit path overlaps Git policy')


def _assert_edit_scope(paths: Mapping[str, NativeFileDigests]) -> None:
    if not paths:
        fail(PersistenceConflictError, 'at least one native artifact edit required')
    for path in paths:
        if any(parent.as_posix() in paths for parent in PurePosixPath(path).parents):
            fail(PersistenceConflictError, 'overlapping native artifact edit paths')


def _observe_file[Observed](operation: Callable[[], Observed]) -> Observed | None:
    """Only absence has no file state. Propagate permission and other I/O errors."""
    with suppress(FileNotFoundError):
        return operation()
    return None


def read_native_target(target: Path) -> bytes | None:
    """Read a validated target; only absence represents a missing baseline."""
    return _observe_file(target.read_bytes)


def _native_target(root: Path, path: str) -> Path:
    """Resolve a validated relative path without following links or gitlinks."""
    relative = PurePosixPath(path)
    for parent in reversed(relative.parents[:-1]):
        directory = root / parent
        metadata = _observe_file(directory.lstat)
        if metadata is not None and not S_ISDIR(metadata.st_mode):
            fail(PersistenceConflictError, 'native file parent is not a directory')
        if _observe_file((directory / '.git').lstat) is not None:
            fail(PersistenceConflictError, 'native file is in a nested Git worktree')
    target = root / relative
    metadata = _observe_file(target.lstat)
    if metadata is not None and not S_ISREG(metadata.st_mode):
        fail(PersistenceConflictError, 'native target is not a regular file')
    return target


class _ReplaceFile(Protocol):
    """Atomic replacement shared with the managed projection writer."""

    def __call__(
        self,
        path: Path,
        encoded: bytes,
        *,
        mode: int | None = None,
        create: bool = False,
    ) -> None:
        """Publish complete bytes atomically, optionally requiring a new path."""


class NativeFileWrite:
    """Apply native edits and retain only the worktree changes this write owns."""

    def __init__(self, root: Path, replace_file: _ReplaceFile) -> None:
        """Start tracking a single workspace write."""
        self._root = root
        self._replace_file = replace_file
        self._written: list[tuple[NativeArtifactEdit, int | None]] = []
        self._directories: list[Path] = []

    def apply(self, edits: Sequence[NativeArtifactEdit]) -> None:
        """Apply changes only, recording each completed change for rollback."""
        for edit in edits:
            if edit.before == edit.after:
                continue
            target = _native_target(self._root, edit.path)
            self._create_parents(target)
            mode = None if edit.before is None else S_IMODE(target.stat().st_mode)
            self._replace_file(
                target, edit.after, mode=mode, create=edit.before is None
            )
            self._written.append((edit, mode))

    def restore(self) -> None:
        """Undo this write without replacing files that have since changed."""
        for edit, mode in self._written:
            target = _native_target(self._root, edit.path)
            if read_native_target(target) != edit.after:
                continue
            if edit.before is None:
                target.unlink()
            else:
                self._replace_file(target, edit.before, mode=mode)
        for directory in reversed(self._directories):
            directory.rmdir()

    def _create_parents(self, target: Path) -> None:
        for parent in reversed(target.relative_to(self._root).parents[:-1]):
            directory = self._root / parent
            if not directory.exists():
                directory.mkdir()
                self._directories.append(directory)


class NativeWorkspace:
    """Read native files from worktree, index, and immutable Git objects."""

    def __init__(self, root: Path, git: Callable[..., bytes]) -> None:
        """Use the workspace adapter's literal Git command runner."""
        self._root = root
        self._git = _NativeGit(git)

    def assert_baselines(self, head: str, edits: Sequence[NativeArtifactEdit]) -> None:
        """Reject Git/index/worktree state that differs from the exact approval."""
        for edit in edits:
            worktree = read_native_target(_native_target(self._root, edit.path))
            committed = self._git.entry(edit.path, head)
            if committed != self._git.entry(edit.path):
                fail(PersistenceConflictError, 'native destination has staged changes')
            if worktree != edit.before or self._git.blob(committed) != edit.before:
                fail(PersistenceConflictError, 'native artifact baseline mismatch')
            if committed is None:
                self._git.assert_new_parents(head, edit.path)

    def assert_worktree_baselines(self, edits: Sequence[NativeArtifactEdit]) -> None:
        """Check approved worktree bytes again after the publication callback."""
        for edit in edits:
            target = _native_target(self._root, edit.path)
            if read_native_target(target) != edit.before:
                fail(PersistenceConflictError, 'native baseline changed before writing')

    def assert_staged(self, edits: Sequence[NativeArtifactEdit]) -> None:
        """Check exact approved index bytes without staging evidence-only paths."""
        for edit in edits:
            if self._git.blob(self._git.entry(edit.path)) != edit.after:
                fail(
                    PersistenceConflictError, 'staged native artifact content mismatch'
                )

    def assert_commit(
        self,
        commit: str,
        parent: str,
        metadata: Mapping[str, NativeFileDigests],
    ) -> None:
        """Verify native commit evidence and deny later working or committed drift."""
        for path, digests in metadata.items():
            self._assert_current_file(commit, path, digests['after_sha256'])
            old_file = self._git.entry(path, parent)
            if _digest(self._git.blob(old_file)) != digests['before_sha256']:
                fail(PersistenceConflictError, 'native artifact parent bytes mismatch')

    def _assert_current_file(
        self, commit: str, path: str, expected_digest: str
    ) -> None:
        worktree = read_native_target(_native_target(self._root, path))
        committed = self._git.entry(path, commit)
        head_file = self._git.entry(path, 'HEAD')
        if committed != head_file or committed != self._git.entry(path):
            fail(PersistenceConflictError, 'native artifact Git tree changed')
        encoded = self._git.blob(committed)
        if worktree != encoded or _digest(encoded) != expected_digest:
            fail(PersistenceConflictError, 'native artifact commit bytes mismatch')


class _NativeGit:
    """Read regular files from literal Git tree and index paths."""

    def __init__(self, git: Callable[..., bytes]) -> None:
        """Share the adapter's configured Git command runner."""
        self._git = git

    def entry(self, path: str, tree: str | None = None) -> _GitEntry | None:
        """Return the normal-mode blob ID at one exact path."""
        if tree is None:
            return _file_entry(path, self._index(path), indexed=True)
        return _file_entry(path, self._tree(tree, path), indexed=False)

    def blob(self, entry: _GitEntry | None) -> bytes | None:
        """Read the exact bytes of an entry if present."""
        if entry is None:
            return None
        return self._git('cat-file', 'blob', entry[1].decode())

    def assert_new_parents(self, head: str, path: str) -> None:
        """Refuse to replace an indexed or tracked ancestor with a directory."""
        relative = PurePosixPath(path)
        ancestors = relative.parents[:-1]
        parents = tuple(parent.as_posix() for parent in ancestors)
        if not parents:
            return
        parent_names = {parent.encode() for parent in parents}
        for entries in (self._tree(head, *parents), self._index(*parents)):
            if any(_file_path(row) in parent_names for row in entries.split(b'\x00')):
                fail(PersistenceConflictError, 'native parent overlaps a Git file')

    def _index(self, *paths: str) -> bytes:
        return self._git('ls-files', '--stage', '-z', '--', *paths)

    def _tree(self, tree: str, *paths: str) -> bytes:
        return self._git('ls-tree', '-z', tree, '--', *paths)


def _file_path(row: bytes) -> bytes:
    return b'' if row.startswith(b'040000 ') else row.partition(b'\t')[2]


def _file_entry(
    path: str,
    output: bytes,
    *,
    indexed: bool,
) -> _GitEntry | None:
    if not output:
        return None
    details, _, name = output[:-1].partition(b'\t')
    mode, first, last = details.split(b' ', 2)
    if mode not in _REGULAR_MODES or name != path.encode():
        fail(PersistenceConflictError, 'native Git path is not a single regular file')
    if indexed:
        if last != b'0':
            fail(PersistenceConflictError, 'invalid native Git index entry')
        return mode, first
    if first != b'blob':
        fail(PersistenceConflictError, 'invalid native Git tree entry')
    return mode, last
