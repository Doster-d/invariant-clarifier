"""Verify a closed file inventory and assemble one role's projection."""

import hashlib
import shutil
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from types import MappingProxyType
from typing import Literal

from invariant_clarification_experiments.task.allowlist import agent_routes
from invariant_clarification_experiments.task.inventory import (
    CARD,
    MANIFEST,
    BundleError,
    Inventory,
    open_regular,
)
from invariant_clarification_experiments.task.metadata import read_metadata

Role = Literal['agent', 'developer', 'evaluator']
_OWNER_ONLY = 0o700
_VERIFIER_ENTRY = 'harbor/tests/test.sh'


@dataclass(frozen=True, slots=True)
class Bundle:
    """A checked filesystem snapshot of an offline, curator-owned directory."""

    tree: Inventory
    digests: Mapping[str, str]
    agent_files: Mapping[str, str]

    def projection(self, role: Role) -> Mapping[str, str]:
        """Return source-to-destination mappings for exactly one role."""
        if role == 'agent':
            return self.agent_files
        if role == 'developer':
            return {CARD: CARD}
        if role == 'evaluator':
            return {name: name for name in self.digests}
        raise BundleError('unsupported-projection-role')


def _digest(path: Path) -> str:
    with open_regular(path) as stream:
        digest = hashlib.file_digest(stream, 'sha256')
        return f'sha256:{digest.hexdigest()}'


def _check_inventory(tree: Inventory, digests: Mapping[str, str]) -> None:
    if tree.files != frozenset(digests):
        raise BundleError('manifest-inventory-mismatch')
    for name, checksum in digests.items():
        if _digest(tree.root / name) != checksum:
            raise BundleError('checksum-mismatch')


def load_bundle(root: Path) -> Bundle:
    """Check every input file and validate the metadata that links them."""
    tree = Inventory.scan(root)
    contract_digest = _digest(root / MANIFEST)
    metadata = read_metadata(tree.read)
    digests = {**metadata.delivery.manifest, MANIFEST: contract_digest}
    _check_inventory(tree, digests)
    routes = agent_routes(tree, metadata.inputs, digests)
    return Bundle(tree, MappingProxyType(digests), routes)


def _write_checked(bundle: Bundle, source: str, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with open_regular(bundle.tree.root / source) as stream, target.open('xb') as output:
        shutil.copyfileobj(stream, output)
    if _digest(target) != bundle.digests[source]:
        raise BundleError('changed-during-projection')
    if source == _VERIFIER_ENTRY:
        target.chmod(_OWNER_ONLY)


def _check_destination(root: Path, destination: Path) -> None:
    with suppress(FileNotFoundError):
        destination.lstat()
        raise BundleError('destination-exists')
    try:
        inside_bundle = destination.resolve().is_relative_to(root.resolve())
    except RuntimeError as error:
        raise BundleError('invalid-destination') from error
    if inside_bundle:
        raise BundleError('destination-inside-bundle')


def project(bundle: Bundle, role: Role, destination: Path) -> None:
    """Publish a role directory only after every staged copy passes verification."""
    _check_destination(bundle.tree.root, destination)
    with TemporaryDirectory(
        dir=destination.parent, prefix='.experiment-task-'
    ) as staged:
        staging = Path(staged) / 'projection'
        staging.mkdir(mode=_OWNER_ONLY)
        for source, relative in bundle.projection(role).items():
            _write_checked(bundle, source, staging / relative)
        _check_destination(bundle.tree.root, destination)
        staging.rename(destination)
