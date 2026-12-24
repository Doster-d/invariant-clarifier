"""Load a validated experiment bundle into an agent-only runtime context."""
# flake8: noqa: WPS202

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from invariant_clarification.domain.errors import fail


class LiveSessionError(RuntimeError):
    """The selected live task cannot be used safely."""


@dataclass(frozen=True, slots=True)
class _Projection:  # noqa: WPS338
    root: Path
    agent_root: Path
    developer_root: Path
    context: str

    @staticmethod  # noqa: WPS602
    def _safe_project(  # noqa: WPS602
        root: Path,
        role: str,
        destination: Path,
    ) -> None:
        try:
            _project(root, role, destination)
        except (OSError, UnicodeError, ValueError):
            fail(LiveSessionError, 'cannot create safe task projections')

    @staticmethod  # noqa: WPS602
    def _safe_context(root: Path) -> str:  # noqa: WPS602
        try:
            return _agent_context(root)
        except (OSError, UnicodeError, ValueError):
            fail(LiveSessionError, 'cannot create safe task projections')

    @classmethod
    def create(cls, root: Path, destination: Path) -> _Projection:
        destination = _safe_destination(destination)
        agent_root = destination / 'agent'
        developer_root = destination / 'developer'
        cls._safe_project(root, 'agent', agent_root)
        cls._safe_project(root, 'developer', developer_root)
        return cls(
            root=root,
            agent_root=agent_root,
            developer_root=developer_root,
            context=cls._safe_context(agent_root),
        )


@dataclass(frozen=True, slots=True)
class PreparedTask:
    """Validated task metadata and the separate role projections."""

    task_id: str
    task_version: int
    bundle_root: Path
    projection_root: Path
    developer_card: Path
    agent_context: str
    bundle_digest: str
    projection_digest: str
    developer_digest: str

    @classmethod
    def from_projection(  # noqa: PLR0913, WPS211
        cls,
        *,
        task_id: str,
        task_version: int,
        bundle_root: Path,
        projection_root: Path,
        developer_card: Path,
        bundle_digest: str,
        projection_digest: str,
        developer_digest: str,
    ) -> PreparedTask:
        """Reopen an existing checked projection without exposing other roles."""
        _validate_bundle(bundle_root)
        actual_task_id, actual_task_version = _read_manifest(bundle_root)
        if (actual_task_id, actual_task_version) != (task_id, task_version):
            fail(LiveSessionError, 'stored task identity does not match the bundle')
        if _bundle_digest(bundle_root) != bundle_digest:
            fail(LiveSessionError, 'selected experiment bundle changed')
        agent_context = _agent_context(projection_root)
        if _digest_text(agent_context) != projection_digest:
            fail(LiveSessionError, 'stored agent projection changed')
        expected_card = (
            projection_root.parent / 'developer' / 'participant' / 'developer-card.md'
        )
        if developer_card != expected_card:
            fail(LiveSessionError, 'stored developer card path changed')
        if _developer_digest(developer_card) != developer_digest:
            fail(LiveSessionError, 'stored developer card changed')
        return cls(
            task_id=task_id,
            task_version=task_version,
            bundle_root=bundle_root,
            projection_root=projection_root,
            developer_card=developer_card,
            agent_context=agent_context,
            bundle_digest=bundle_digest,
            projection_digest=projection_digest,
            developer_digest=developer_digest,
        )


def _safe_destination(destination: Path) -> Path:
    if destination.is_symlink() or any(
        ancestor.is_symlink() for ancestor in destination.parents
    ):
        fail(LiveSessionError, 'projection destination symlink is not allowed')
    try:
        destination.mkdir(mode=0o700, parents=True, exist_ok=True)
        metadata = destination.stat()
    except OSError:
        fail(LiveSessionError, 'cannot create projection destination')
    if metadata.st_uid != os.getuid() or metadata.st_mode & 0o077:
        fail(LiveSessionError, 'projection destination must be owner-only')
    return destination


def _validate_bundle(root: Path) -> None:
    completed = subprocess.run(  # noqa: S603
        [
            sys.executable,
            '-m',
            'scripts.experiment_task',
            'validate',
            str(root),
        ],
        cwd=_validator_cwd(),
        capture_output=True,
        check=False,
        text=True,
    )
    if completed.returncode != 0:
        fail(LiveSessionError, 'selected experiment bundle changed')


def _developer_digest(path: Path) -> str:
    if path.is_symlink() or any(ancestor.is_symlink() for ancestor in path.parents):
        fail(LiveSessionError, 'developer card path symlink is not allowed')
    try:
        metadata = path.stat()
        if not path.is_file() or metadata.st_uid != os.getuid():
            fail(LiveSessionError, 'developer card is not an owner file')
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        fail(LiveSessionError, 'developer card is unreadable')


def _read_manifest(root: Path) -> tuple[str, int]:
    try:
        manifest = json.loads((root / 'delivery_contract.json').read_text('utf-8'))
    except (OSError, UnicodeError, json.JSONDecodeError):
        fail(LiveSessionError, 'cannot validate selected experiment bundle')
    if not isinstance(manifest, dict):
        fail(LiveSessionError, 'selected bundle manifest must be an object')
    task_id = manifest.get('task_id')
    task_version = manifest.get('task_version')
    if not isinstance(task_id, str) or not task_id.strip():
        fail(LiveSessionError, 'selected bundle has no task identifier')
    if not isinstance(task_version, int) or isinstance(task_version, bool):
        fail(LiveSessionError, 'selected bundle has no task version')
    return task_id, task_version


def _bundle_digest(root: Path) -> str:
    try:
        return hashlib.sha256(
            (root / 'delivery_contract.json').read_bytes()
        ).hexdigest()
    except OSError:
        fail(LiveSessionError, 'selected experiment bundle is unreadable')


def _digest_text(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def prepare_task(bundle_root: Path, destination: Path) -> PreparedTask:
    """Validate a bundle and create separate agent and developer projections."""
    root = bundle_root.resolve()
    task_id, task_version = _read_manifest(root)
    projection = _Projection.create(root, destination)
    developer_card = projection.developer_root / 'participant' / 'developer-card.md'
    return PreparedTask(
        task_id=task_id,
        task_version=task_version,
        bundle_root=projection.root,
        projection_root=projection.agent_root,
        developer_card=developer_card,
        agent_context=projection.context,
        bundle_digest=_bundle_digest(projection.root),
        projection_digest=_digest_text(projection.context),
        developer_digest=_developer_digest(developer_card),
    )


def _project(root: Path, role: str, destination: Path) -> None:
    completed = subprocess.run(  # noqa: S603
        [
            sys.executable,
            '-m',
            'scripts.experiment_task',
            'project',
            str(root),
            role,
            str(destination),
        ],
        cwd=_validator_cwd(),
        capture_output=True,
        check=False,
        text=True,
    )
    if completed.returncode != 0:
        fail(LiveSessionError, 'experiment bundle projection was rejected')


def _validator_cwd() -> Path:
    package_root = Path(__file__).resolve().parents[2]
    return package_root if (package_root / 'scripts').is_dir() else package_root.parent


def _agent_context(root: Path) -> str:
    if not root.is_dir() or root.is_symlink():
        fail(LiveSessionError, 'agent projection is missing')
    entries = sorted(root.rglob('*'))
    for entry in entries:
        if entry.is_symlink():
            fail(LiveSessionError, 'agent projection contains a symlink')
    sections = [_context_section(root, entry) for entry in entries if entry.is_file()]
    if not sections:
        fail(LiveSessionError, 'agent projection is empty')
    return '\n\n'.join(sections)


def _context_section(root: Path, path: Path) -> str:
    relative = path.relative_to(root).as_posix()
    if relative.startswith(('participant/', 'source/', 'tests/')):
        fail(LiveSessionError, 'private material entered the agent projection')
    text = _read_context_file(path)
    return f'### {relative}\n{text}'


def _read_context_file(path: Path) -> str:
    try:
        file_size = path.stat().st_size
    except OSError:
        fail(LiveSessionError, 'agent projection contains unreadable data')
    if file_size > 2 * 1024 * 1024:
        fail(LiveSessionError, 'agent projection file is too large')
    try:
        return path.read_text('utf-8')
    except (OSError, UnicodeError):
        fail(LiveSessionError, 'agent projection contains unreadable data')
