"""Inventory regular files without following links or suppressing scan errors."""

import os
import stat
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from io import BufferedReader
from pathlib import Path, PurePosixPath

from invariant_clarification_experiments.task._bundle_models import (
    SWE_CLAR_SOURCE,
    SWT_BENCH_SOURCE,
)
from invariant_clarification_experiments.task.paths import portable

MANIFEST = 'delivery_contract.json'
CARD = 'participant/developer-card.md'
INSTRUCTION = 'harbor/instruction.md'
DOCKERFILE = 'harbor/environment/Dockerfile'
WORKSPACE = 'harbor/environment/workspace/'
ENVIRONMENT_COMPOSE = 'harbor/environment/docker-compose.yaml'
_SOURCE_RECORDS = frozenset((SWT_BENCH_SOURCE, SWE_CLAR_SOURCE))
_REQUIRED = frozenset(
    (
        MANIFEST,
        CARD,
        INSTRUCTION,
        DOCKERFILE,
        'input.yaml',
        'preparation.yaml',
        'source/evidence/sources.yaml',
        'harbor/task.toml',
        'harbor/tests/Dockerfile',
        'harbor/tests/test.sh',
        'harbor/tests/requirement_units.yaml',
        'harbor/tests/observations.jsonl',
        'harbor/tests/reproduction.yaml',
    ),
)
_ALLOWED_FILES = _REQUIRED | _SOURCE_RECORDS | {ENVIRONMENT_COMPOSE}
_ALLOWED_TREES = ('source/evidence/', WORKSPACE, 'harbor/tests/')
_ALLOWED_DIRS = frozenset(
    parent.as_posix()
    for path in _ALLOWED_FILES | {f'{WORKSPACE}file'}
    for parent in PurePosixPath(path).parents
)
_MAX_DOCUMENT = 16_777_216  # 16 MiB
_OPEN_FLAGS = getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)


class BundleError(ValueError):
    """The bundle or projection violates the filesystem contract."""


def _is_file(path: Path, name: str) -> bool:
    entry = path.lstat()
    if path.is_junction() or stat.S_ISLNK(entry.st_mode):
        raise BundleError('link-not-allowed')
    tree_member = name.startswith(_ALLOWED_TREES)
    if stat.S_ISDIR(entry.st_mode) and (tree_member or name in _ALLOWED_DIRS):
        return False
    if (
        stat.S_ISREG(entry.st_mode)
        and entry.st_nlink == 1
        and (tree_member or name in _ALLOWED_FILES)
    ):
        return True
    raise BundleError('unlisted-or-nonregular-file')


@contextmanager
def open_regular(path: Path) -> Generator[BufferedReader, None, None]:
    """Read a regular single-link file without following its final component."""
    with os.fdopen(os.open(path, os.O_RDONLY | _OPEN_FLAGS), 'rb') as stream:
        entry = os.fstat(stream.fileno())
        if not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1:
            raise BundleError('not-an-unlinked-regular-file')
        yield stream


@dataclass(frozen=True, slots=True)
class Inventory:
    """A closed inventory of paths within a curator-owned directory."""

    root: Path
    files: frozenset[str]

    @classmethod
    def scan(cls, root: Path) -> 'Inventory':
        """Validate the shape and identify the complete file set."""
        if not stat.S_ISDIR(root.lstat().st_mode) or root.is_junction():
            raise BundleError('invalid-bundle-directory')
        files = _scan_names(root)
        if not _REQUIRED.issubset(files) or files.isdisjoint(_SOURCE_RECORDS):
            raise BundleError('missing-required-file')
        if _SOURCE_RECORDS.issubset(files):
            raise BundleError('multiple-source-records')
        return cls(root, files)

    def read(self, name: str) -> bytes:
        """Read a bounded manifest document by exact relative path."""
        if name not in self.files:
            raise BundleError('unlisted-document')
        with open_regular(self.root / name) as stream:
            document = stream.read(_MAX_DOCUMENT + 1)
        if len(document) > _MAX_DOCUMENT:
            raise BundleError('oversize-document')
        return document


def _entries(root: Path, parent: Path) -> Iterator[tuple[str, bool]]:
    for path in parent.iterdir():
        name = path.relative_to(root).as_posix()
        regular = _is_file(path, name)
        yield name, regular
        if not regular:
            yield from _entries(root, path)


def _scan_names(root: Path) -> frozenset[str]:
    names: set[str] = set()
    folded: set[str] = set()
    for name, regular in _entries(root, root):
        if not portable(name) or name.casefold() in folded:
            raise BundleError('invalid-or-conflicting-path')
        folded.add(name.casefold())
        if regular:
            names.add(name)
    return frozenset(names)
