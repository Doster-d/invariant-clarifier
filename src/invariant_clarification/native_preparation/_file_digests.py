"""Bind a disposable project's approved file paths to exact bytes."""

from collections.abc import Mapping, Sequence
from hashlib import sha256
from pathlib import Path, PurePosixPath
from stat import S_ISREG

from invariant_clarification.domain.errors import fail

type FileDigests = tuple[tuple[str, str], ...]


class FileSnapshotError(ValueError):
    """The selected path set could not establish a stable snapshot."""


def file_digests(files: Mapping[str, bytes]) -> FileDigests:
    """Hash exactly one byte stream per selected native file."""
    entries = files.items()
    pairs = ((path, sha256(blob).hexdigest()) for path, blob in entries)
    return tuple(sorted(pairs))


def snapshot_digests(root: Path, paths: Sequence[str]) -> FileDigests:
    """Read and hash the exact selected regular files beneath the project root."""
    return file_digests({path: _read_run_file(root, path) for path in paths})


def _read_run_file(root: Path, path: str) -> bytes:
    name = PurePosixPath(path)
    if name.is_absolute() or '..' in name.parts or name.as_posix() != path:
        fail(FileSnapshotError, 'prepared run requires canonical project files')
    try:
        blob = _read_regular_file(root / path)
    except (OSError, RuntimeError) as error:
        message = 'could not read a prepared run project file'
        raise FileSnapshotError(message) from error
    return blob


def _read_regular_file(planned: Path) -> bytes:
    resolved = planned.resolve(strict=True)
    if planned != resolved or not S_ISREG(planned.stat().st_mode):
        fail(FileSnapshotError, 'prepared run requires regular project files')
    return planned.read_bytes()
