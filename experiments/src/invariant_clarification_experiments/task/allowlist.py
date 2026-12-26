"""Enforce deny-by-default disclosure for the agent projection."""

from collections.abc import Mapping
from pathlib import PurePosixPath
from types import MappingProxyType

from invariant_clarification_experiments.task.inventory import (
    DOCKERFILE,
    INSTRUCTION,
    WORKSPACE,
    BundleError,
    Inventory,
)
from invariant_clarification_experiments.task.metadata import Inputs
from invariant_clarification_experiments.task.paths import distinct, portable

_FIXED = MappingProxyType(
    {INSTRUCTION: 'instruction.md', DOCKERFILE: 'environment/Dockerfile'}
)
_AGENT_WORKSPACE = 'environment/workspace/'
_ARCHIVES = frozenset(
    (
        '.a',
        '.ar',
        '.cpio',
        '.zip',
        '.tar',
        '.gz',
        '.tgz',
        '.xz',
        '.bz2',
        '.7z',
        '.rar',
        '.whl',
    )
)
_ARCHIVE_PREFIXES = ('!<arch>\n', '!<thin>\n', '070701', '070702', '070707')


def _allowed(source: str, destination: str) -> bool:
    fixed_route = _FIXED.get(source)
    if fixed_route is not None:
        return fixed_route == destination
    return source.startswith(WORKSPACE) and destination.startswith(_AGENT_WORKSPACE)


def _route_map(inputs: Inputs) -> dict[str, str]:
    routes = {entry.source: entry.destination for entry in inputs.files}
    destinations = list(routes.values())
    if len(routes) != len(inputs.files) or not distinct(destinations):
        raise BundleError('conflicting-agent-paths')
    return routes


def _reviewed_text(tree: Inventory, source: str) -> None:
    payload = tree.read(source).decode('utf-8')
    if payload.startswith(_ARCHIVE_PREFIXES):
        raise BundleError('archive-agent-file')
    if any(not char.isprintable() and char not in '\t\n\r' for char in payload):
        raise BundleError('opaque-agent-file')


def _is_archive(name: str) -> bool:
    return bool(_ARCHIVES.intersection(PurePosixPath(name.lower()).suffixes))


def _check_path(source: str, destination: str) -> None:
    if not portable(destination) or not _allowed(source, destination):
        raise BundleError('forbidden-agent-path')
    if _is_archive(source) or _is_archive(destination):
        raise BundleError('archive-agent-file')


def agent_routes(
    tree: Inventory,
    inputs: Inputs,
    digests: Mapping[str, str],
) -> Mapping[str, str]:
    """Return the checked source and destination pairs for agent input."""
    routes = _route_map(inputs)
    workspace = {path for path in tree.files if path.startswith(WORKSPACE)}
    if routes.keys() != workspace | _FIXED.keys():
        raise BundleError('agent-allowlist-mismatch')
    private = {digests[path] for path in digests.keys() - routes.keys()}
    for source, destination in routes.items():
        _check_path(source, destination)
        if digests[source] in private:
            raise BundleError('private-content-duplicate')
        _reviewed_text(tree, source)
    return MappingProxyType(routes)
