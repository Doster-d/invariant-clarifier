"""Export synthetic test registries with the Reqstool version pinned by CI."""

import shutil
import subprocess
from pathlib import Path

import pytest

_CLI_TIMEOUT = 15


def export_reqstool_registry(registry: Path) -> str:
    """Validate the existing local registry and return its unfiltered JSON export."""
    executable = shutil.which('reqstool')
    if executable is None:
        pytest.skip('Reqstool 1.1.0 is installed by the quality CI job')
    version = _reqstool_output(executable, registry, '--version')
    assert version.splitlines()[0] == '1.1.0'
    _reqstool_output(executable, registry, 'validate', 'local', '-p', '.')
    return _reqstool_output(
        executable,
        registry,
        'export',
        '--no-filters',
        'local',
        '-p',
        '.',
    )


def _reqstool_output(executable: str, registry: Path, *arguments: str) -> str:
    completed = subprocess.run(  # noqa: S603
        [executable, *arguments],
        cwd=registry,
        capture_output=True,
        check=False,
        text=True,
        timeout=_CLI_TIMEOUT,
    )
    assert completed.returncode == 0, completed.stderr or completed.stdout
    return completed.stdout
