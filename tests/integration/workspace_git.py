"""Run Git commands inside disposable integration test repositories."""

import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from invariant_clarification.persistence.workspace._git import (
    GitWorkspaceTimeoutError,
)
from invariant_clarification.persistence.workspace._git import (
    git_environment as _base_git_environment,
)
from invariant_clarification.persistence.workspace._git import run_git as _base_run_git


def initialize_git(root: Path) -> None:
    """Create a repository with isolated hooks, excludes, and stable file bytes."""
    git_text(root, 'init', '--quiet', '--template=')
    hooks = root / '.git/hooks'
    hooks.mkdir()
    excludes = root / '.git/test-excludes'
    excludes.touch()
    for key, setting in {
        'user.email': 'tests@example.invalid',
        'user.name': 'Integration Tests',
        'commit.gpgsign': 'false',
        'core.autocrlf': 'false',
        'core.hooksPath': str(hooks),
        'core.excludesFile': str(excludes.resolve()),
    }.items():
        git_text(root, 'config', key, setting)


def git_text(root: Path, *arguments: str) -> str:
    """Read Git output intended for line-based assertions."""
    return git_bytes(root, *arguments).decode().strip()


def git_bytes(root: Path, *arguments: str) -> bytes:
    """Run Git in the disposable repository without caller Git settings."""
    return subprocess.run(  # noqa: S603
        ['git', '-C', str(root), *arguments],  # noqa: S607
        check=True,
        capture_output=True,
        env=git_environment(),
    ).stdout


def git_environment() -> dict[str, str]:
    """Run real Git without system configuration or machine-wide attributes."""
    environment = _base_git_environment()
    environment['GIT_CONFIG_NOSYSTEM'] = '1'
    environment['GIT_ATTR_NOSYSTEM'] = '1'
    return environment


@dataclass(frozen=True, slots=True)
class TimeoutAfterGit:
    """Simulate a lost result only after the selected Git operation completes."""

    verb: str

    def __call__(
        self,
        command: Sequence[str],
        *,
        environment: Mapping[str, str],
        stdin: bytes | None,
        allow_missing: bool,
        commits: bool,
    ) -> bytes:
        """Return real Git output or raise the runner's sanitized timeout."""
        output = _base_run_git(
            command,
            environment=environment,
            stdin=stdin,
            allow_missing=allow_missing,
            commits=commits,
        )
        if self.verb in command:
            raise GitWorkspaceTimeoutError
        return output
