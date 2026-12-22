"""Capture preparation evidence for one exact disposable test snapshot."""

from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

from invariant_clarification.atdd_preparation.evidence import (
    ExpectedCheck,
    PreparationEvidence,
)
from invariant_clarification.atdd_preparation.plugin import PreparationPlugin
from invariant_clarification.domain.errors import fail
from invariant_clarification.native_preparation._file_digests import (
    FileDigests,
    FileSnapshotError,
    snapshot_digests,
)


def capture_run(
    paths: Sequence[str],
    checks: Iterable[ExpectedCheck],
    root: Path,
    run: Callable[[PreparationPlugin], int],
) -> tuple[FileDigests, PreparationEvidence]:
    """Observe only the supplied checks and files in the caller's isolated root.

    The caller must stage the committed baseline and supply the isolated run.
    Taking snapshots before and after the callback is not process isolation.
    The callback must execute the supplied plugin, not replay serialized reports.
    """
    if len(set(paths)) != len(paths):
        fail(FileSnapshotError, 'prepared run files must be distinct')
    try:
        root = root.resolve(strict=True)
    except (OSError, RuntimeError) as error:
        message = 'could not resolve the prepared run root'
        raise FileSnapshotError(message) from error
    before = snapshot_digests(root, paths)
    plugin = PreparationPlugin(checks, project_root=root)
    report = plugin.evidence(run(plugin))
    if before != snapshot_digests(root, paths):
        fail(FileSnapshotError, 'native preparation files changed during the run')
    return before, report
