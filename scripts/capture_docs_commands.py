"""Record real command output from the synthetic documentation scenarios."""

# flake8: noqa: WPS201, WPS202

import argparse
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Mapping, Sequence
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from textwrap import dedent
from typing import TypedDict

from rich.console import CONSOLE_SVG_FORMAT, Console
from rich.text import Text
from scripts.docs_capture_svg import size_terminal_svg

from invariant_clarification.service import LocalVerificationService

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / 'docs-site/docs'
OUTPUT = DOCS / 'assets/media/terminal'
PUBLICATION_TEST = (
    'tests/integration/test_native_service_gate.py::test_native_red_survives_restart'
)
MCP_HOST, MCP_PORT = '127.0.0.1', 8765
READY_LOG = f'Uvicorn running on http://{MCP_HOST}:{MCP_PORT}'.encode()
STARTUP_TIMEOUT = 15
COMMAND_TIMEOUT = 30
STOP_TIMEOUT = 5
UTF8 = 'utf-8'
ENABLED = '1'
TERMINAL_PADDING = 4
COMPACT_COLUMNS = 38
CAPTURE_TITLES = {
    'native-files': 'Generated checks',
    'pytest-outcomes': 'External pytest',
    'git-commit': 'Git publication',
    'git-reopened': 'Reopened session',
    'mcp-response': 'MCP client response',
}
# Rich's default template references CDN-hosted fonts; use local monospace only.
SVG_FORMAT = re.sub(
    r'    @font-face \{\{.*?    \}\}\n', '', CONSOLE_SVG_FORMAT, flags=re.DOTALL
).replace('font-family: arial;', 'font-family: monospace;')

# Run pytest from the target copy, in a fresh process for each observation.
CLASSIFIER = """
import json
from contextlib import redirect_stdout
from io import StringIO

import pytest
from invariant_clarification.atdd_preparation import ExpectedCheck, PreparationPlugin

checks = (
    ExpectedCheck(
        'checks/test_target.py::test_repeats_are_removed', 'remove-all-repeats',
    ),
    ExpectedCheck(
        'checks/test_unique.py::test_unique_values_are_unchanged',
        'preserve-unique-values',
    ),
)
plugin = PreparationPlugin(checks)
with redirect_stdout(StringIO()):
    status = pytest.main(
        ['-q', '-p', 'no:cacheprovider', '--', *(node.node_id for node in checks)],
        plugins=[plugin],
    )
report = plugin.evidence(status)
print(json.dumps({
    'exit_code': report.exit_code,
    'ready': report.ready,
    'nodes': {node.check.node_id: node.outcome for node in report.nodes},
    'issues': sorted({f'{issue.reason} ({issue.phase})' for issue in report.issues}),
}))
"""


class Report(TypedDict):
    """Fields printed by the external pytest observation."""

    exit_code: int
    ready: bool
    nodes: dict[str, str]
    issues: list[str]


def _command(command: Sequence[str], root: Path, env: Mapping[str, str]) -> str:
    completed = subprocess.run(  # noqa: S603
        command,
        cwd=root,
        env=env,
        timeout=COMMAND_TIMEOUT,
        check=False,
        capture_output=True,
        text=True,
        encoding=UTF8,
    )
    if completed.returncode:
        message = (
            f'{command[0]} exited {completed.returncode}\n'
            f'{completed.stdout}{completed.stderr}'
        )
        raise RuntimeError(message)
    return completed.stdout.strip()


def _environment_without(prefix: str) -> dict[str, str]:
    inherited = os.environ.items()
    return {key: setting for key, setting in inherited if not key.startswith(prefix)}


def _pytest(command: Sequence[str], root: Path) -> str:
    env = _environment_without('PYTEST_')
    env.update(PYTEST_DISABLE_PLUGIN_AUTOLOAD=ENABLED, PYTHONDONTWRITEBYTECODE=ENABLED)
    return _command([sys.executable, *command], root, env)


def _publication_fixture(scratch: Path) -> Path:
    base = scratch / 'pytest'
    command = [
        '-m',
        'pytest',
        '-q',
        '-p',
        'no:cacheprovider',
        '--basetemp',
        str(base),
        PUBLICATION_TEST,
    ]
    sys.stdout.write(f'{_pytest(command, ROOT)}\n')
    # pytest may also create a symlink named after the current fixture.
    workspaces = {path.resolve() for path in base.glob('*/workspace/.git')}
    if len(workspaces) != 1:
        message = 'Expected one temporary repository from the publication example.'
        raise RuntimeError(message)
    return workspaces.pop().parent.parent


def _capture(output: Path, name: str, response: str) -> None:
    text = Text.from_ansi(response.expandtabs(2))
    desktop_columns = max(map(len, text.plain.splitlines())) + TERMINAL_PADDING
    title = CAPTURE_TITLES[name]
    _capture_svg(output / f'{name}.svg', title, text, desktop_columns)
    _capture_svg(output / f'{name}-compact.svg', title, text, COMPACT_COLUMNS)
    sys.stdout.write(f'{response}\n\n')


def _capture_svg(path: Path, title: str, text: Text, columns: int) -> None:
    console = Console(file=StringIO(), width=columns, record=True)
    console.print(text)
    svg = console.export_svg(title=title, unique_id=path.stem, code_format=SVG_FORMAT)
    path.write_text(size_terminal_svg(svg), encoding=UTF8)
    viewbox = svg.split('viewBox="', 1)[1].split('"', 1)[0]
    width, height = viewbox.split()[2:]
    sys.stdout.write(f'{path.name} ({width} x {height})\n')


def _classify(root: Path) -> Report:
    return json.loads(_pytest(['-c', CLASSIFIER], root))


def _classification_output(scratch: Path, sandbox: Path) -> str:
    observed = _classify(sandbox)
    broken = scratch / 'broken-target'
    shutil.copytree(sandbox, broken)
    (broken / 'native_target.py').write_text(
        'def remove_repeats(items):\n'
        '    raise RuntimeError("example target unavailable")\n',
        encoding=UTF8,
    )
    technical = _classify(broken)
    comparison = (
        observed['ready'],
        observed['exit_code'],
        technical['ready'],
        technical['exit_code'],
        technical['issues'],
    )
    if comparison != (True, 1, False, 1, ['phase_failed (call)']):
        message = f'Unexpected pytest classification: {observed!r}, {technical!r}'
        raise RuntimeError(message)
    return '\n\n'.join(
        (
            _format_report('Baseline target', observed),
            _format_report('Target raises RuntimeError', technical),
        )
    )


def _node_lines(node_id: str) -> str:
    return node_id.replace('::', '\n  ::', 1)


def _format_report(label: str, report: Report) -> str:
    issues = ', '.join(report['issues']) or 'none'
    return '\n'.join(
        (
            label,
            f'pytest exit_code: {report["exit_code"]}    ready: {report["ready"]}',
            *(
                f'{_node_lines(node)}\n    {outcome}'
                for node, outcome in report['nodes'].items()
            ),
            f'issues: {issues}',
        )
    )


def _git_show(fixture: Path) -> str:
    env = _environment_without('GIT_')
    env.update(
        GIT_CONFIG_NOSYSTEM=ENABLED, HOME=str(fixture), XDG_CONFIG_HOME=str(fixture)
    )
    git = shutil.which('git')
    if git is None:
        message = 'Git is required to capture the publication commit.'
        raise RuntimeError(message)
    return _command(
        [
            git,
            'show',
            '--format=commit %h%nparent %p%n%s',
            '--name-status',
            'HEAD',
            '--',
            'checks',
            'requirements.yml',
            'software_verification_cases.yml',
            '.invariant-clarification/artifacts/current.json',
        ],
        fixture / 'workspace',
        env,
    )


def _reopen(fixture: Path) -> str:
    state = LocalVerificationService(
        fixture / 'service.sqlite3', project_root=fixture / 'workspace'
    ).open_project()
    authorization = state.authorization
    if authorization is None:
        message = 'The published authorization was not restored from SQLite.'
        raise RuntimeError(message)
    change = next(
        record for record in state.artifact_results if record.kind == 'change'
    )
    summary = [
        f'commit_id:\n  {change.commit_id}',
        f'session_revision: {state.session_revision}',
        f'evidence_mode: {authorization.evidence_mode}',
    ]
    for check in authorization.prepared_checks:
        summary.extend((_node_lines(check.check_id), f'    passed: {check.passed}'))
        if not check.passed:
            summary.append(f'    expected_mismatch: {check.expected_mismatch}')
    return '\n'.join(summary)


async def _await_server(stream: asyncio.StreamReader) -> None:
    startup = bytearray()
    while line := await stream.readline():
        if READY_LOG in line:
            return
        startup.extend(line)
    message = f'The MCP server did not start:\n{startup.decode(errors="replace")}'
    raise RuntimeError(message)


async def _stop_server(server: asyncio.subprocess.Process) -> None:
    if server.returncode is not None:
        return
    server.terminate()
    try:
        await asyncio.wait_for(server.communicate(), STOP_TIMEOUT)
    except TimeoutError:
        server.kill()
        await server.communicate()


def _mcp_client_source() -> str:
    # Execute the Python body published in the loopback example, not a duplicate.
    page = (DOCS / 'integrations/mcp.md').read_text(encoding=UTF8)
    example = re.search(
        r'^## [^\n]+\{ #loopback-example \}[ \t]*\n(.*?)(?=^## |\Z)',
        page,
        flags=re.MULTILINE | re.DOTALL,
    )
    if example is None:
        message = 'The loopback example heading was not found.'
        raise ValueError(message)
    blocks = re.findall(
        r"python - <<'PY'\n(.*?)\n    PY\n",
        example[1],
        flags=re.DOTALL,
    )
    if len(blocks) != 1:
        message = 'The loopback example must contain exactly one Python heredoc.'
        raise ValueError(message)
    return dedent(blocks[0])


async def _mcp_output(scratch: Path) -> str:
    command = (
        sys.executable,
        '-c',
        'from invariant_clarification.cli import main; main()',
        'serve',
        '--host',
        MCP_HOST,
        '--port',
        str(MCP_PORT),
        '--database',
        str(scratch / 'mcp.sqlite3'),
    )
    server = await asyncio.create_subprocess_exec(
        *command,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        cwd=ROOT,
        env={**os.environ, 'PYTHONUNBUFFERED': ENABLED},
    )
    try:  # noqa: WPS501
        return await _mcp_client_output(server.stdout)
    finally:
        await _stop_server(server)


async def _mcp_client_output(stream: asyncio.StreamReader | None) -> str:
    if stream is None:
        message = 'MCP startup output was not captured.'
        raise RuntimeError(message)
    await asyncio.wait_for(_await_server(stream), STARTUP_TIMEOUT)
    env = {**os.environ, 'NO_PROXY': MCP_HOST, 'no_proxy': MCP_HOST}
    return _command([sys.executable, '-c', _mcp_client_source()], ROOT, env)


def _scenarios(scratch: Path) -> dict[str, str]:
    fixture = _publication_fixture(scratch)
    sandbox = fixture / 'pytest-sandbox'
    checks = sorted((sandbox / 'checks').iterdir())
    return {
        'native-files': '\n'.join(str(path.relative_to(sandbox)) for path in checks),
        'pytest-outcomes': _classification_output(scratch, sandbox),
        'git-commit': _git_show(fixture),
        'git-reopened': _reopen(fixture),
        'mcp-response': asyncio.run(_mcp_output(scratch)),
    }


def _save_captures(output: Path, responses: Mapping[str, str]) -> None:
    with TemporaryDirectory(prefix='.capture-', dir=output) as name:
        staging = Path(name)
        for stem, response in responses.items():
            _capture(staging, stem, response)
        for capture in staging.iterdir():
            capture.replace(output / capture.name)


def main() -> None:
    """Regenerate the documentation SVGs from isolated command runs."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=OUTPUT, help='SVG destination')
    output = parser.parse_args().output
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='docs-commands-') as name:
        responses = _scenarios(Path(name))
    _save_captures(output, responses)


if __name__ == '__main__':
    main()
