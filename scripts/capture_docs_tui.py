"""Capture the real demo TUI in fresh SQLite sessions, without a network listener."""

# flake8: noqa: WPS201, WPS202

import argparse
import asyncio
import re
import subprocess
import sys
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from html import unescape
from os import environ
from pathlib import Path
from tempfile import TemporaryDirectory

from fastmcp import Client
from scripts.docs_capture_svg import size_terminal_svg
from textual.pilot import Pilot

from invariant_clarification import service, tui

_OUTPUT = Path('docs-site/docs/assets/media/tui')
_SIZE = (92, 24)
_COMPACT_SIZE = (40, 36)
_CAPTURE_TIMEOUT = 30
_CAPTURE_ENV_OVERRIDES = (
    'NO_COLOR',
    'TEXTUAL_SCREENSHOT',
    'TEXTUAL_SCREENSHOT_FILENAME',
    'TEXTUAL_SCREENSHOT_LOCATION',
)
type _Session = tuple[Pilot[None], tui.McpVerificationClient]
_COPIES = 'C1: Keep one copy of each value'
_REMOVE = 'C2: Remove every repeated value'
_QUESTION = "Question: {'input': [1, 2, 2, 3], 'result': [1, 3]}"
_NO_AUTHORIZATION = 'Implementation is not authorized yet.'


@asynccontextmanager
async def _open(database: Path, size: tuple[int, int]) -> AsyncGenerator[_Session]:
    server = service.create_mcp_server(service.LocalVerificationService(database))
    async with Client(server) as mcp_client:
        client = tui.McpVerificationClient.from_fastmcp_client(mcp_client)
        app = tui.DuplicateRemovalApp(client)
        app.theme = 'textual-dark'
        async with app.run_test(size=size) as pilot:
            yield pilot, client


async def _compact_svg(pilot: Pilot[None], panels: tuple[str, ...]) -> str:
    # Keep the widgets' natural wrapping; omit only chrome and unrelated panels.
    for chrome in pilot.app.query('Header, #actions, Footer'):
        chrome.display = False
    content = pilot.app.query('VerticalScroll > Static')
    for panel in content:
        panel.display = panel.id in panels
    await pilot.resize_terminal(*_COMPACT_SIZE)
    bottom = max(panel.region.bottom for panel in content if panel.display)
    await pilot.resize_terminal(_COMPACT_SIZE[0], bottom)
    svg = pilot.app.export_screenshot(title='TUI panel fragment', simplify=True)
    return svg.replace('font-family: arial;', 'font-family: sans-serif;', 1)


async def _frame(
    frames: dict[str, str],
    pilot: Pilot[None],
    name: str,
    *visible: str,
    panels: tuple[str, ...],
    top: str | None = None,
) -> None:
    if pilot.app.size.width == _COMPACT_SIZE[0]:
        name = f'{name}-compact'
        svg = await _compact_svg(pilot, panels)
    else:
        if top is not None:
            pilot.app.query_one(top).scroll_visible(
                animate=False, top=True, immediate=True
            )
        await pilot.pause()
        svg = pilot.app.export_screenshot(simplify=True)
    # Inspect the exported text, not the widgets: a panel can be outside the viewport.
    parts = re.findall(r'<text\b[^>]*>(.*?)</text>', svg)
    text = ' '.join(unescape(' '.join(parts)).split())
    missing = [line for line in visible if line not in text]
    if missing or 'Error:' in text or re.search(r'\b(?:g[12]\b|g2_)', text.lower()):
        message = f'{name}: missing {missing} or unexpected content; visible: {text}'
        raise RuntimeError(message)
    # Keep the native rendering but do not load remote fonts in standalone SVGs.
    svg = re.sub(r'    @font-face \{\n[^}]+\}\n', '', svg)
    frames[f'{name}.svg'] = size_terminal_svg(svg)


async def _capture_session(  # noqa: WPS217
    frames: dict[str, str],
    database: Path,
    size: tuple[int, int],
) -> None:
    async with _open(database, size) as (pilot, client):
        opened = await client.get_state()
        await _frame(
            frames,
            pilot,
            'open-comparison',
            f'{_COPIES} [active]',
            f'{_REMOVE} [active]',
            "Observation: {'input': [1, 2, 2, 3], 'result': [1, 2, 3]} "
            'Verdicts: C1=P, C2=F',
            "Observation: {'input': [1, 2, 2, 3], 'result': [1, 3]} "
            'Verdicts: C1=F, C2=P',
            panels=('candidates', 'observations'),
        )
        await _frame(
            frames,
            pilot,
            'question-verdicts',
            f'{_QUESTION} Verdicts: C1=F, C2=P Decisions: none',
            panels=('question', 'decisions'),
            top='#question',
        )
        await pilot.press('d')
        deferred = await client.get_state()
        if (
            deferred.current_question != opened.current_question
            or deferred.candidates != opened.candidates
            or [entry.answer for entry in deferred.decisions] != ['defer']
        ):
            message = 'Defer did not save the answer and preserve the original question'
            raise RuntimeError(message)
        await pilot.press('q')
    async with _open(database, size) as (pilot, client):
        if await client.get_state() != deferred:
            message = 'Reopening did not restore the deferred session'
            raise RuntimeError(message)
        await _frame(
            frames,
            pilot,
            'defer-reopened',
            f'{_QUESTION} Verdicts: C1=F, C2=P Decisions: defer',
            panels=('question', 'decisions'),
            top='#observations',
        )


async def _record_demo_check(
    client: tui.McpVerificationClient, *, passed: bool
) -> None:
    state = await client.get_state()
    trace = state.verification_set.requirement_revision
    submitted = await client.record_prepared_checks(
        [
            {
                'check_id': 'check-deduplicate',
                'change_id': 'demo-change',
                'scope': trace.scope,
                'requirement_id': trace.requirement_id,
                'revision': trace.revision,
                'svc_ids': trace.svc_ids,
                'passed': passed,
            }
        ],
        'demo-change',
        'demo-decision',
        state.session_revision,
    )
    if (
        submitted.readiness.ready != passed
        or (submitted.authorization is not None) != passed
    ):
        message = f'Unexpected readiness or authorization for demo check with {passed=}'
        raise RuntimeError(message)


async def _capture_approval(  # noqa: WPS213, WPS217
    frames: dict[str, str],
    database: Path,
    size: tuple[int, int],
) -> None:
    async with _open(database, size) as (pilot, client):
        await pilot.press('a')
        await _frame(
            frames,
            pilot,
            'accept-exclude',
            f'{_COPIES} [excluded]',
            f'{_REMOVE} [active]',
            'Question: resolved',
            'Decisions: accept',
            panels=('candidates', 'question', 'decisions'),
        )
        await pilot.press('p')
        if not any(
            entry.candidate_id == 'C2' and entry.status == 'selected'
            for entry in (await client.get_state()).candidates
        ):
            message = 'Approve did not select C2'
            raise RuntimeError(message)
        await _frame(
            frames,
            pilot,
            'approve-rule',
            'Decisions: accept',
            'approved_rule: committed',
            'Approved rule revision: 2',
            'Readiness: blocked (evidence mode: demo)',
            panels=('decisions', 'readiness', 'artifacts'),
            top='#artifacts',
        )
        await _record_demo_check(client, passed=False)
        await pilot.press('f5')
        await _frame(
            frames,
            pilot,
            'readiness-check-failed',
            'Readiness: blocked (evidence mode: demo)',
            'prepared_check_failed: Check check-deduplicate failed.',
            _NO_AUTHORIZATION,
            'Approved rule revision: 2',
            panels=('readiness', 'artifacts'),
            top='#artifacts',
        )
        await _record_demo_check(client, passed=True)
        await pilot.press('f5')
        await _frame(
            frames,
            pilot,
            'readiness-authorized',
            'Readiness: ready (evidence mode: demo)',
            'Diagnostics: none',
            'Implementation authorization: authorized',
            'Authorization revision: 2',
            panels=('readiness', 'artifacts'),
            top='#artifacts',
        )


async def _capture(database_dir: Path, size: tuple[int, int]) -> dict[str, str]:
    frames: dict[str, str] = {}
    await _capture_session(frames, database_dir / 'session.sqlite3', size)
    await _capture_approval(frames, database_dir / 'accept.sqlite3', size)
    for name, key, visible in (
        (
            'reject-keep-copies',
            'r',
            (f'{_COPIES} [active]', f'{_REMOVE} [excluded]', 'Decisions: reject'),
        ),
        (
            'propose-copy',
            'n',
            (
                'C1-proposal-2: Keep one copy of each value [active]',
                'Decisions: propose',
            ),
        ),
    ):
        async with _open(database_dir / f'{name}.sqlite3', size) as (pilot, _):
            # Run one app at a time: Textual captures process stdout and stderr.
            await pilot.press(key)  # noqa: WPS476
            await _frame(  # noqa: WPS476
                frames,
                pilot,
                name,
                'Question: resolved',
                *visible,
                panels=('candidates', 'question', 'decisions'),
            )
    return frames


async def _capture_sizes(scratch: Path) -> dict[str, str]:
    desktop = scratch / 'desktop'
    compact = scratch / 'compact'
    desktop.mkdir()
    compact.mkdir()
    return await _capture(desktop, _SIZE) | await _capture(compact, _COMPACT_SIZE)


def _capture_to(output: Path) -> None:
    with TemporaryDirectory(prefix='clarifier-docs-tui-') as scratch:
        frames = asyncio.run(_capture_sizes(Path(scratch)))
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='.capture-', dir=output) as staging:
        staged = Path(staging)
        for name in frames:
            (staged / name).write_text(frames[name], encoding='utf-8', newline='\n')
        for name in frames:
            (staged / name).replace(output / name)
    print(f'Captured {len(frames)} SVG screenshots in {output}')  # noqa: WPS421


def main() -> None:
    """Regenerate the documentation SVGs from the repository root."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        '--output', type=Path, default=_OUTPUT, help='SVG output directory'
    )
    output = parser.parse_args().output
    # Textual reads these settings at import time, before any app is started.
    capture_env = {
        key: setting
        for key, setting in environ.items()
        if key not in _CAPTURE_ENV_OVERRIDES
    }
    subprocess.run(  # noqa: S603 - fixed Python code; the path is a separate argument.
        [
            sys.executable,
            '-c',
            (
                'from pathlib import Path\n'
                'from sys import argv\n'
                'from scripts.capture_docs_tui import _capture_to\n'
                '_capture_to(Path(argv[1]))\n'
            ),
            str(output),
        ],
        env=capture_env,
        timeout=_CAPTURE_TIMEOUT,
        check=True,
    )


if __name__ == '__main__':
    main()
