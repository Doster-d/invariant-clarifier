"""Run the installed CLI with an audited loopback-only socket boundary."""

from __future__ import annotations

import sys
from contextlib import nullcontext
from functools import partial
from importlib import import_module
from pathlib import Path
from runpy import run_path
from typing import TYPE_CHECKING
from unittest.mock import patch

if TYPE_CHECKING:
    from invariant_clarification.tui import DuplicateRemovalApp


def _deny_egress(log: Path, event: str, arguments: tuple[object, ...]) -> None:
    if event == 'socket.getaddrinfo':
        host = arguments[0]
    elif event in {'socket.connect', 'socket.sendto'}:
        address = arguments[1]
        if not isinstance(address, tuple):
            return  # Local IPC uses Unix-domain sockets, not IP addresses.
        host = address[0]
    else:
        return
    if host not in ('127.0.0.1', b'127.0.0.1'):
        with log.open('a', encoding='utf-8') as blocked:
            blocked.write(f'{event}: {host!r}\n')
        message = 'Network access outside the test loopback is blocked.'
        raise PermissionError(message)


async def _open_demo_in_terminal(app: DuplicateRemovalApp) -> None:
    async with app.run_test():
        candidates = app.query_one('#candidates').render()
        assert 'Keep one copy of each value' in str(candidates)
        assert 'input' in str(app.query_one('#question').render())


def _main() -> None:
    _, blocked_path, executable, *arguments = sys.argv
    sys.argv = [executable, *arguments]
    sys.addaudithook(partial(_deny_egress, Path(blocked_path)))

    terminal = (
        patch.object(
            import_module('invariant_clarification.tui').DuplicateRemovalApp,
            'run_async',
            _open_demo_in_terminal,
        )
        if arguments[0] == 'tui'
        else nullcontext()
    )
    with terminal:
        run_path(executable, run_name='__main__')


if __name__ == '__main__':
    _main()
