"""Exercise the installed MCP listener over a real loopback socket."""

import asyncio
from asyncio.subprocess import STDOUT, Process
from contextlib import AsyncExitStack, suppress
from os import environ
from pathlib import Path
from shutil import which
from sys import executable as python_executable
from sysconfig import get_path

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs

_PROBE = Path(__file__).with_name('loopback_probe.py')
_PROXY_KEYS = ('http_proxy', 'https_proxy', 'all_proxy', 'no_proxy')
_PROBE_TIMEOUT_SECONDS = 10

_ADDRESS_FILE = 'listener-address'
_ADDRESS_POLL_SECONDS = 0.01


async def _listener_address(listener: Process, directory: Path) -> str:
    address = directory / _ADDRESS_FILE
    while listener.returncode is None:
        with suppress(FileNotFoundError):
            return address.read_text(encoding='ascii')
        await asyncio.sleep(_ADDRESS_POLL_SECONDS)
    startup_log = (directory / 'serve.log').read_text(
        encoding='utf-8', errors='replace'
    )
    pytest.fail(f'CLI listener did not start:\n{startup_log}')


async def _loopback_url(listener: Process, directory: Path) -> str:
    host, port = (await _listener_address(listener, directory)).split()
    assert host == '127.0.0.1'
    _, connection = await asyncio.open_connection(host, int(port))
    connection.close()
    await connection.wait_closed()
    return f'http://{host}:{port}/mcp'


async def _stop_probe(probe: Process) -> None:
    with suppress(ProcessLookupError):
        probe.kill()
    await probe.wait()


async def _launch_probe(
    directory: Path, environment: dict[str, str], command: str, *arguments: str
) -> Process:
    executable = which('invariant-clarifier', path=get_path('scripts'))
    assert executable is not None, 'invariant-clarifier console script is not installed'
    with (directory / f'{command}.log').open('wb') as log:
        return await asyncio.create_subprocess_exec(
            python_executable,
            _PROBE,
            directory / 'blocked-network.log',
            directory / _ADDRESS_FILE,
            executable,
            command,
            *arguments,
            cwd=directory,
            env=environment,
            stdout=log,
            stderr=STDOUT,
        )


async def _open_demo_over_loopback(
    directory: Path, environment: dict[str, str]
) -> None:
    async with AsyncExitStack() as cleanup:
        async with asyncio.timeout(_PROBE_TIMEOUT_SECONDS):
            listener = await _launch_probe(
                directory,
                environment,
                'serve',
                '--port',
                '0',
                '--database',
                'service.sqlite3',
            )
            cleanup.push_async_callback(_stop_probe, listener)
            url = await _loopback_url(listener, directory)
        async with asyncio.timeout(_PROBE_TIMEOUT_SECONDS):
            terminal = await _launch_probe(directory, environment, 'tui', '--url', url)
            cleanup.push_async_callback(_stop_probe, terminal)
            await terminal.wait()
        assert terminal.returncode == 0, (directory / 'tui.log').read_text(
            encoding='utf-8', errors='replace'
        )


@pytest.mark.parametrize(
    ('proxy', 'check_for_updates'),
    [
        (None, 'stable'),
        ('http', 'stable'),
        ('socks5', 'stable'),
        ('socks5', 'off'),
    ],
    ids=['direct', 'ambient-http', 'ambient-socks', 'ambient-socks-client'],
)
@SVCs('invariant-clarification:SVC_CORE_APP_0004.2')
def test_serve_cli_opens_project_over_loopback(
    tmp_path: Path, proxy: str | None, check_for_updates: str
) -> None:
    """Open the demo through the TUI with external socket attempts blocked."""
    environment = {
        key: setting
        for key, setting in environ.items()
        if key.lower() not in _PROXY_KEYS
    }
    environment.update(
        FASTMCP_CHECK_FOR_UPDATES=check_for_updates,
        FASTMCP_LOG_LEVEL='ERROR',
        TEMP=str(tmp_path),
        TMP=str(tmp_path),
        TMPDIR=str(tmp_path),
        FASTMCP_SHOW_SERVER_BANNER='true',
        XDG_CACHE_HOME=str(tmp_path / 'cache'),
    )
    if proxy is not None:
        proxy_url = f'{proxy}://192.0.2.1:8080'
        for key in ('HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY'):
            environment[key] = proxy_url
            environment[key.lower()] = proxy_url

    asyncio.run(_open_demo_over_loopback(tmp_path, environment))

    assert (tmp_path / 'service.sqlite3').is_file()
    blocked = tmp_path / 'blocked-network.log'
    assert not blocked.exists(), blocked.read_text(encoding='utf-8')
