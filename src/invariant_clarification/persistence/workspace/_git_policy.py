"""Guard native workspace commands against executable Git configuration."""

import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from invariant_clarification.domain.errors import PersistenceConflictError, fail
from invariant_clarification.persistence.workspace._git import (
    HEAD_FILTERS,
    GitWorkspaceCommandError,
    GitWorkspaceSourceUnsupportedError,
)

_PUBLICATION_HOOKS = (
    'pre-commit',
    'prepare-commit-msg',
    'commit-msg',
    'post-commit',
    'post-index-change',
    'reference-transaction',
    'pre-auto-gc',
)
_NUL = b'\x00'
_FILTER_ARGS = ('check-attr', '-z', '--stdin')
_FILTER_COMMANDS = (
    (*_FILTER_ARGS, 'filter'),
    (*_FILTER_ARGS, '--cached', 'filter'),
    HEAD_FILTERS,
)


class _GitText(Protocol):
    def __call__(
        self,
        *arguments: str,
        exact: bool = False,
        allow_missing: bool = False,
    ) -> str: ...


class _GitBytes(Protocol):
    def __call__(
        self,
        *arguments: str,
        allow_missing: bool = False,
        stdin: bytes | None = None,
    ) -> bytes: ...


@dataclass(frozen=True, slots=True)
class NativeGitPolicy:
    """Check Git status and write preconditions for a native workspace."""

    project_root: Path
    managed_directory: str
    git_text: _GitText
    git_bytes: _GitBytes

    def assert_status_safe(self, paths: Sequence[str] = ()) -> None:
        """Check prospective paths before Git can refresh its index."""
        self._assert_fsmonitor_safe()
        drivers = self.git_bytes(
            'config',
            '--name-only',
            '--get-regexp',
            r'^filter\..+\.(clean|process)$',
            allow_missing=True,
        )
        # A path-limited commit can still refresh files outside the write set.
        scope = () if drivers else (self.managed_directory,)
        indexed = self.git_bytes('ls-files', '--cached', '-z', '--', *scope)
        committed = self.git_bytes(
            'ls-tree', '-r', '--name-only', '-z', 'HEAD', '--', *scope
        )
        all_paths = {os.fsencode(path) for path in paths}
        all_paths.update(indexed.split(_NUL))
        all_paths.update(committed.split(_NUL))
        all_paths.discard(b'')
        self._assert_filters_safe(all_paths, drivers)

    def assert_write_safe(self, paths: Sequence[str]) -> None:
        """Reject Git policies that can modify the verified candidate during commit."""
        self.assert_status_safe(paths)
        if self.git_text('config', '--get-regexp', r'^hook\.', allow_missing=True):
            fail(PersistenceConflictError, 'configured Git hooks block native writes')
        resolved = self.git_text('rev-parse', '--git-path', 'hooks', exact=True)
        hooks_dir = self.project_root / resolved.removesuffix('\n')
        for hook in _PUBLICATION_HOOKS:
            if os.access(hooks_dir / hook, os.X_OK):
                fail(PersistenceConflictError, f'Git hook {hook} blocks native writes')

    def _assert_fsmonitor_safe(self) -> None:
        # An external monitor could execute during even a read-only Git status.
        try:
            setting = self.git_text(
                'config',
                '--type=bool',
                '--get',
                'core.fsmonitor',
                allow_missing=True,
            )
        except GitWorkspaceCommandError:
            fail(PersistenceConflictError, 'Git fsmonitor blocks native writes')
        if setting not in {'', 'false'}:
            fail(PersistenceConflictError, 'Git fsmonitor blocks native writes')

    def _assert_filters_safe(self, paths: set[bytes], drivers: bytes) -> None:
        # Git uses the same output for unset attributes and equally named drivers.
        ambiguous = (b'filter.unset.', b'filter.unspecified.')
        if paths and any(
            driver.startswith(ambiguous) for driver in drivers.splitlines()
        ):
            fail(PersistenceConflictError, 'Git clean filters block native writes')
        # With no paths in scope, the same source command still checks support.
        requested = _NUL.join(paths) + _NUL if paths else b''
        for command in _FILTER_COMMANDS if paths else (HEAD_FILTERS,):
            try:
                attributes = self.git_bytes(*command, stdin=requested)
            except GitWorkspaceSourceUnsupportedError:
                fail(
                    PersistenceConflictError,
                    'native workspace requires Git with check-attr --source support; '
                    'upgrade Git',
                )
            filters = attributes.split(_NUL)[2::3]
            if any(state not in {b'unspecified', b'unset'} for state in filters):
                fail(PersistenceConflictError, 'Git clean filters block native writes')
