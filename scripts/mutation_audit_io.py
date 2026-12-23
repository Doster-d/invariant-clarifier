"""Run audit commands and persist evidence outside their working directory."""

import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
from contextlib import ExitStack, suppress
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic

ENCODING = 'utf-8'
PACKAGE = Path('src/invariant_clarification')
LOCK_INPUTS = (
    '.python-version',
    'pyproject.toml',
    'uv.lock',
    'README.md',
    'LICENSE',
    'THIRD_PARTY_NOTICES.md',
)
SUPPORT = ('scripts/zotero_bibliography.py',)
EXPLICIT_SUPPORT = (
    PACKAGE / 'integrations/specmgr/_markdown.py',
    PACKAGE / 'service/_loopback.py',
    Path('tests/integration/session_history_fixtures.py'),
)
INTERRUPT_GRACE_SECONDS = 10
TIMEOUT_EXIT = 124

type TestPaths = tuple[str, ...] | list[str]


class AuditError(Exception):
    """The audit could not complete its requested work."""


AUDIT_ERRORS = (AuditError, OSError, subprocess.SubprocessError, ValueError)


def write_json(path: Path, payload: object) -> None:
    """Atomically publish JSON evidence without truncating an existing report."""
    serialized = json.dumps(payload, ensure_ascii=False, indent=2)
    with ExitStack() as cleanup:
        with NamedTemporaryFile(
            mode='w',
            encoding=ENCODING,
            prefix=f'.{path.name}.',
            dir=path.parent,
            delete=False,
        ) as temporary:
            replacement = Path(temporary.name)
            cleanup.callback(replacement.unlink, missing_ok=True)
            temporary.write(serialized)
            temporary.write('\n')
        replacement.replace(path)


def program(name: str) -> str:
    """Resolve an executable before launching it."""
    executable = shutil.which(name)
    if executable is None:
        msg = f'{name} is required'
        raise AuditError(msg)
    return executable


def environment(work: Path) -> dict[str, str]:
    """Avoid forwarding private variables or using the user's home."""
    home = work / 'home'
    home.mkdir()
    env = {
        'PATH': os.environ['PATH'],
        'HOME': str(home),
        'LANG': 'C.UTF-8',
        'GIT_CONFIG_NOSYSTEM': '1',
        'PYTHONNOUSERSITE': '1',
        'UV_NO_PROGRESS': '1',
    }
    cache_dir = os.environ.get('UV_CACHE_DIR')
    if cache_dir is not None:
        env['UV_CACHE_DIR'] = cache_dir
    return env


def wait_for_process(process: subprocess.Popen, timeout: int | None) -> int:
    """Give timed-out workers time to persist partial results before killing them."""
    try:
        return process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGINT)
        with suppress(subprocess.TimeoutExpired):
            process.wait(timeout=INTERRUPT_GRACE_SECONDS)
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        return TIMEOUT_EXIT


@dataclass
class Snapshot:
    """Copy and fingerprint only the audit's allowed repository inputs."""

    repo: Path
    work: Path
    env: dict[str, str]

    def capture(
        self, modules: list[str], tests: TestPaths, includes: list[str]
    ) -> dict[str, str]:
        """Select tracked inputs plus explicit additions before opening any file."""
        paths = self._tracked_paths()
        paths.update(
            self._eligible_path(PACKAGE / module, python=True) for module in modules
        )
        for path in EXPLICIT_SUPPORT:
            if path not in paths:
                paths.add(self._eligible_path(path, python=True))
        for name in (*tests, *includes):
            self._add_path(paths, name, include=name in includes)
        return self._copy(paths)

    def _tracked_paths(self) -> set[Path]:
        """Get the tracked input names from Git without following symlinks."""
        roots = (str(PACKAGE), 'tests', *SUPPORT, *LOCK_INPUTS)
        tracked = subprocess.check_output(  # noqa: S603
            [shutil.which('git') or '/usr/bin/git', 'ls-files', '-z', '--', *roots],
            cwd=self.repo,
            env=self.env,
        )
        return {Path(os.fsdecode(name)) for name in tracked.split(b'\0') if name}

    def _add_path(self, paths: set[Path], name: str, *, include: bool) -> None:
        """Add an explicitly selected test or Python source in the allowlist."""
        path = self._eligible_path(Path(name), python=include)
        allowed_source = include and path.is_relative_to(PACKAGE)
        if not (path.is_relative_to('tests') or allowed_source):
            msg = f'path is outside the audit input allowlist: {path}'
            raise AuditError(msg)
        if path.is_file() and path not in paths:
            paths.add(self._eligible_path(path, python=True))

    def _eligible_path(self, path: Path, *, python: bool) -> Path:
        """Reject non-repository paths and symlinks before copying or executing."""
        source = self.repo / path
        invalid_python = python and (source.suffix != '.py' or not source.is_file())
        if (
            path.is_absolute()
            or source.resolve() != source
            or not source.exists()
            or invalid_python
        ):
            msg = f'not an eligible repository path: {path}'
            raise AuditError(msg)
        return path

    def _copy(self, paths: set[Path]) -> dict[str, str]:
        """Do not follow tracked symlinks or copy a deleted path."""
        hashes = {}
        for path in sorted(paths):
            source = self.repo / path
            if source.resolve() != source or not source.is_file():
                continue
            payload = source.read_bytes()
            target = self.work / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)
            hashes[path.as_posix()] = hashlib.sha256(payload).hexdigest()
        return hashes


@dataclass
class Audit:
    """Keep disposable inputs separate from persistent command evidence."""

    work: Path
    output: Path
    env: dict[str, str]

    def run(
        self, name: str, *argv: str, timeout: int | None = None, required: bool = True
    ) -> int:
        """Log output and stop the process group on timeout."""
        started = monotonic()
        log_name = name if name.endswith('.diff') else f'{name}.log'
        path = self.output / log_name
        status = self._run_logged(path, argv, timeout)
        self._record(name, argv, status, monotonic() - started)
        sys.stdout.write(f'{name}: exit {status} ({path.name})\n')
        sys.stdout.flush()
        if required and status:
            msg = f'{name} failed; see {path}'
            raise AuditError(msg)
        return status

    def _run_logged(
        self, path: Path, argv: tuple[str, ...], timeout: int | None
    ) -> int:
        with (
            path.open('wb') as log,
            subprocess.Popen(  # noqa: S603
                argv,
                cwd=self.work,
                env=self.env,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            ) as process,
        ):
            return wait_for_process(process, timeout)

    def _record(
        self, name: str, argv: tuple[str, ...], status: int, elapsed: float
    ) -> None:
        """Append machine-readable stage evidence as soon as the command ends."""
        entry = {
            'stage': name,
            'argv': argv,
            'exit': status,
            'seconds': round(elapsed, 3),
        }
        with (self.output / 'commands.jsonl').open('a', encoding=ENCODING) as timeline:
            timeline.write(f'{json.dumps(entry)}\n')
