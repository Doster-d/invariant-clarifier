"""Exercise the installed MCP listener over a real loopback socket."""

import asyncio
import re
from asyncio.subprocess import PIPE, STDOUT, Process
from contextlib import AsyncExitStack, suppress
from os import environ
from pathlib import Path
from shutil import which
from sysconfig import get_path

import pytest
from fastmcp import Client

from invariant_clarification.service.models import StateResponse

# Uvicorn reports the actual port after binding; FastMCP logs the requested 0.
_BOUND_ADDRESS = re.compile(rb'Uvicorn running on (http://127\.0\.0\.1:[0-9]+)')


async def _loopback_url(listener: Process) -> str:
    output = listener.stdout
    assert output is not None
    startup_log = bytearray()
    async for line in output:
        match = _BOUND_ADDRESS.search(line)
        if match is not None:
            origin = match[1].decode()
            return f'{origin}/mcp'
        startup_log.extend(line)
    pytest.fail(f'CLI listener did not start:\n{startup_log.decode(errors="replace")}')


async def _stop_listener(listener: Process) -> None:
    with suppress(ProcessLookupError):
        listener.kill()
    await listener.communicate()


async def _open_project_over_loopback(directory: Path) -> StateResponse:
    executable = which('invariant-clarifier', path=get_path('scripts'))
    assert executable is not None, 'invariant-clarifier console script is not installed'
    listener = await asyncio.create_subprocess_exec(
        executable,
        'serve',
        '--host',
        '127.0.0.1',
        '--port',
        '0',
        '--database',
        'service.sqlite3',
        cwd=directory,
        env={**environ, 'FASTMCP_LOG_LEVEL': 'INFO'},
        stdout=PIPE,
        stderr=STDOUT,
    )
    async with AsyncExitStack() as cleanup:
        cleanup.push_async_callback(_stop_listener, listener)
        async with asyncio.timeout(10):
            async with Client(await _loopback_url(listener)) as client:
                opened = await client.call_tool('open_project', {})
                return StateResponse.model_validate(opened.structured_content)


def test_serve_cli_opens_project_over_loopback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Open the default project through the documented Streamable HTTP endpoint."""
    monkeypatch.setenv('no_proxy', '127.0.0.1')

    opened = asyncio.run(_open_project_over_loopback(tmp_path))

    assert opened.project_id == 'kt-02-control-scenario'
    assert (tmp_path / 'service.sqlite3').is_file()
