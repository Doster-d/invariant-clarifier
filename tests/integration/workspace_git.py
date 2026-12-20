"""Run Git commands inside disposable integration test repositories."""

import os
import subprocess
from pathlib import Path


def initialize_git(root: Path) -> None:
    """Create a repository with isolated hooks and stable file bytes."""
    git_text(root, 'init', '--quiet', '--template=')
    hooks = root / '.git/hooks'
    hooks.mkdir()
    for key, setting in {
        'user.email': 'tests@example.invalid',
        'user.name': 'Integration Tests',
        'commit.gpgsign': 'false',
        'core.autocrlf': 'false',
        'core.hooksPath': str(hooks),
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
        env={
            key: setting
            for key, setting in os.environ.items()
            if not key.startswith('GIT_')
        },
    ).stdout
