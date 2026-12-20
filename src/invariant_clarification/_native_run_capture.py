"""Capture preparation evidence for one exact disposable test snapshot."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path, PurePosixPath

from invariant_clarification.atdd_preparation import (
    PreparationEvidence,
    PreparationPlugin,
)
from invariant_clarification.domain.errors import fail
from invariant_clarification.native_check_generation import NativeCheckPlan
from invariant_clarification.native_decision_binding import NativeRuleStamp

type FileDigests = tuple[tuple[str, str], ...]


class NativeReceiptError(ValueError):
    """The native validators and tests do not describe the same file set."""


@dataclass(frozen=True, slots=True)
class NativePreparationScope:
    """Local operation and exact normative paths selected by the operator."""

    base_commit: str
    change_id: str
    decision_id: str
    verification_revision: int
    normative_paths: tuple[str, ...]
    session_id: str
    rule_scope: str
    required_data: tuple[str, ...]
    rule_stamp: NativeRuleStamp | None = None


@dataclass(frozen=True, slots=True)
class NativeRunEvidence:
    """Couple one external pytest run to the operation and tested file digests."""

    scope: NativePreparationScope
    tested_files: FileDigests
    report: PreparationEvidence


def observe_native_run(
    scope: NativePreparationScope,
    plans: Sequence[NativeCheckPlan],
    root: Path,
    run: Callable[[PreparationPlugin], int],
) -> NativeRunEvidence:
    """Observe pytest in the caller's exact, isolated target snapshot.

    The caller must stage the committed baseline and supply the isolated run.
    Taking snapshots before and after the callback is not process isolation.
    """
    paths = (*scope.normative_paths, *(path for plan in plans for path in plan.files))
    if len(set(paths)) != len(paths):
        fail(NativeReceiptError, 'prepared run files must be distinct')
    root = root.resolve(strict=True)
    before = _run_digests(root, paths)
    plugin = PreparationPlugin((plan.goal.check for plan in plans), project_root=root)
    report = plugin.evidence(run(plugin))
    if before != _run_digests(root, paths):
        fail(NativeReceiptError, 'native preparation files changed during the run')
    return NativeRunEvidence(scope, before, report)


def file_digests(files: Mapping[str, bytes]) -> FileDigests:
    """Hash exactly one byte stream per selected native file."""
    entries = files.items()
    pairs = ((path, sha256(blob).hexdigest()) for path, blob in entries)
    return tuple(sorted(pairs))


def _run_digests(root: Path, paths: Sequence[str]) -> FileDigests:
    return file_digests({path: _read_run_file(root, path) for path in paths})


def _read_run_file(root: Path, path: str) -> bytes:
    name = PurePosixPath(path)
    if name.is_absolute() or '..' in name.parts or name.as_posix() != path:
        fail(NativeReceiptError, 'prepared run requires canonical project files')
    planned = root / path
    if planned != planned.resolve(strict=True) or not planned.is_file():
        fail(NativeReceiptError, 'prepared run requires regular project files')
    return planned.read_bytes()
