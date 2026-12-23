"""Run Git with bounded, noninteractive I/O and sanitized failures."""

import os
import signal
import subprocess
from collections.abc import Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryFile
from typing import BinaryIO

from invariant_clarification.domain.errors import PersistenceConflictError, fail

_READ_TIMEOUT = 15
_COMMIT_TIMEOUT = 60
_USAGE_ERROR = 129
_DIAGNOSTIC_LIMIT = 4096
_UNKNOWN_SOURCE_OPTION = b"error: unknown option `source=HEAD'"
HEAD_FILTERS = ('check-attr', '-z', '--stdin', '--source=HEAD', 'filter')


def git_environment() -> dict[str, str]:
    """Prevent inherited Git options from redirecting workspace operations."""
    environment = {
        key: setting
        for key, setting in os.environ.items()
        if not key.startswith('GIT_')
    }
    environment['GIT_OPTIONAL_LOCKS'] = '0'
    environment['GIT_TERMINAL_PROMPT'] = '0'
    return environment


class GitWorkspaceCommandError(RuntimeError):
    """A Git command failed without exposing its output or arguments."""

    def __init__(self) -> None:
        """Report a sanitized command failure."""
        super().__init__('Git workspace operation failed')


class GitWorkspaceSourceUnsupportedError(GitWorkspaceCommandError):
    """Git does not recognize the option to read attributes from a tree."""


class GitWorkspaceTimeoutError(RuntimeError):
    """Git stopped responding; a publication outcome cannot be inferred."""

    def __init__(self) -> None:
        """Report a sanitized timeout without exposing command details."""
        super().__init__('Git workspace operation timed out')


@dataclass(frozen=True, slots=True)
class _GitCommand:
    arguments: Sequence[str]
    environment: Mapping[str, str]
    timeout: int

    def run(self, input_bytes: bytes | None) -> tuple[int, bytes]:
        """Return the exit status and output, classifying only known failures."""
        if (
            input_bytes is None
            or tuple(self.arguments[-len(HEAD_FILTERS) :]) != HEAD_FILTERS
        ):
            return self._run(input_bytes)
        with TemporaryFile() as diagnostic:
            status, output = self._run(input_bytes, stderr=diagnostic)
            if status == _USAGE_ERROR:
                diagnostic.seek(0)
                lines = diagnostic.read(_DIAGNOSTIC_LIMIT).splitlines()
                if _UNKNOWN_SOURCE_OPTION in lines:
                    raise GitWorkspaceSourceUnsupportedError
            return status, output

    def _run(
        self, input_bytes: bytes | None, *, stderr: int | BinaryIO = subprocess.DEVNULL
    ) -> tuple[int, bytes]:
        if os.name == 'posix':
            stdin = subprocess.DEVNULL if input_bytes is None else subprocess.PIPE
            return self._invoke(stdin, subprocess.PIPE, input_bytes, stderr=stderr)
        # Avoid pipe reader/writer threads hanging on a hook's inherited handles.
        with TemporaryFile() as input_file, TemporaryFile() as output_file:
            if input_bytes is not None:
                input_file.write(input_bytes)
                input_file.seek(0)
            status, _ = self._invoke(input_file, output_file, stderr=stderr)
            output_file.seek(0)
            return status, output_file.read()

    def _invoke(
        self,
        stdin: int | BinaryIO,
        stdout: int | BinaryIO,
        input_bytes: bytes | None = None,
        *,
        stderr: int | BinaryIO,
    ) -> tuple[int, bytes]:
        with subprocess.Popen(  # noqa: S603 - fixed Git argv, no shell
            self.arguments,
            stdin=stdin,
            stdout=stdout,
            stderr=stderr,
            env=self.environment
            if stderr == subprocess.DEVNULL
            else {**self.environment, 'LC_ALL': 'C'},
            start_new_session=os.name == 'posix',
        ) as process:
            try:
                output, _ = process.communicate(input_bytes, timeout=self.timeout)
            except subprocess.TimeoutExpired:
                _kill_git(process)
                raise GitWorkspaceTimeoutError from None
            return process.returncode, output or b''


def _kill_git(process: subprocess.Popen[bytes]) -> None:
    if os.name == 'posix':
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    else:
        process.kill()


def run_git(
    command: Sequence[str],
    *,
    environment: Mapping[str, str],
    stdin: bytes | None,
    allow_missing: bool,
    commits: bool,
) -> bytes:
    """Run one Git command, preserving the existing expected-missing status."""
    timeout = _COMMIT_TIMEOUT if commits else _READ_TIMEOUT
    try:
        status, output = _GitCommand(command, environment, timeout).run(stdin)
    except OSError:
        raise GitWorkspaceCommandError from None
    if status == 0:
        return output
    if allow_missing and status == 1:
        return b''
    raise GitWorkspaceCommandError


@dataclass(frozen=True)
class WorkspaceGit:
    """Run literal Git operations against one worktree, never ambient Git state."""

    root: Path

    def text(
        self,
        *arguments: str,
        exact: bool = False,
        allow_missing: bool = False,
        reflog_action: str | None = None,
    ) -> str:
        """Decode command output without trimming when parsing requires exact text."""
        output = self.run(
            *arguments, allow_missing=allow_missing, reflog_action=reflog_action
        )
        decoded = output.decode()
        return decoded if exact else decoded.rstrip('\r\n')

    def run(
        self,
        *arguments: str,
        allow_missing: bool = False,
        reflog_action: str | None = None,
        stdin: bytes | None = None,
    ) -> bytes:
        """Run one command with the workspace's Git argument and I/O policy."""
        environment = git_environment()
        command = ['git', '-C', str(self.root)]
        if arguments[0] != 'check-ignore':
            command.append('--literal-pathspecs')
        if reflog_action is not None:
            environment['GIT_REFLOG_ACTION'] = reflog_action
            command.extend(('-c', 'core.logAllRefUpdates=true'))
        if arguments[0] in {'log', 'show', 'reflog'}:
            command.extend(('-c', 'log.showSignature=false'))
        command.extend(arguments)
        return run_git(
            command,
            environment=environment,
            stdin=stdin,
            allow_missing=allow_missing,
            commits=arguments[0] == 'commit',
        )

    def assert_worktree_root(self) -> None:
        """Disallow writing from a directory merely contained in the worktree."""
        git_root = Path(self.text('rev-parse', '--show-toplevel')).resolve()
        if git_root != self.root:
            fail(PersistenceConflictError, 'project root must be the Git worktree root')

    def head(self) -> str:
        """Return the commit at the configured worktree root."""
        self.assert_worktree_root()
        return self.text('rev-parse', 'HEAD')

    def status_paths(self, paths: Sequence[str]) -> set[str]:
        """Return all modified and untracked paths in the requested scope."""
        output = self.run(
            'status',
            '--porcelain=v1',
            '-z',
            '--no-renames',
            '--untracked-files=all',
            '--ignore-submodules=none',
            '--',
            *paths,
        )
        return {
            row[3:].decode('utf-8', errors='surrogateescape')
            for row in output.split(b'\x00')
            if row
        }

    def restore_index(self, head: str, paths: tuple[str, ...]) -> None:
        """Restore only the staged paths belonging to this attempted write."""
        output = self.run(
            'diff',
            '--cached',
            '--name-only',
            '--no-renames',
            '-z',
            head,
            '--',
            *paths,
        )
        staged = tuple(
            row.decode('utf-8', errors='surrogateescape')
            for row in output.split(b'\x00')
            if row
        )
        if set(staged).difference(paths):
            fail(PersistenceConflictError, 'cannot restore an unexpected index entry')
        if staged:
            self.text('restore', '--staged', '--source', head, '--', *staged)

    def reflog_witnesses(self, action: str) -> list[str]:
        """Return every exact reflog witness for this action, without deduplication."""
        prefix = f'{action}: '
        entries = self.run(
            'reflog',
            'show',
            '--fixed-strings',
            f'--grep-reflog={prefix}',
            '--format=%H%x09%gs',
            'HEAD',
        ).decode()
        matches: list[str] = []
        for line in entries.splitlines():
            entry = line.partition('\t')
            if entry[2].startswith(prefix):
                matches.append(entry[0])
        return matches
