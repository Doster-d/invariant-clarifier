"""Verify terminal launch and command-line help at observable boundaries."""

from contextlib import AbstractAsyncContextManager
from functools import partial
from pathlib import Path
from urllib.parse import urlparse

import fastmcp
import pytest
from fastmcp.utilities.tests import asgi_client
from tests.terminal_actions import click_button

from invariant_clarification import cli
from invariant_clarification.service import LocalVerificationService, create_mcp_server
from invariant_clarification.tui import DuplicateRemovalApp

_TEST_URL = 'http://example.test/terminal/mcp'


async def _accept_in_terminal(app: DuplicateRemovalApp) -> None:
    async with app.run_test() as pilot:
        await click_button(pilot, '#accept')
        assert 'accept' in str(app.query_one('#decisions').render())
        await click_button(pilot, '#approve')


def _connect_to_test_server(
    server: fastmcp.FastMCP,
    url: str,
) -> AbstractAsyncContextManager[fastmcp.Client]:
    assert url == _TEST_URL
    return asgi_client(server, transport='streamable-http', path=urlparse(url).path)


def test_serve_help_explains_loopback_binding(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Advertise the same binding restriction enforced by the server."""
    with pytest.raises(SystemExit) as exited:
        cli.main(['serve', '--help'])

    assert exited.value.code == 0
    help_text = capsys.readouterr().out
    assert '--host' in help_text
    assert 'loopback' in help_text


def test_tui_persists_answer_in_selected_database(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Run the headless terminal against the selected local SQLite file."""
    database = tmp_path / 'state.sqlite3'
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(DuplicateRemovalApp, 'run_async', _accept_in_terminal)

    cli.main(['tui', '--database', str(database)])

    persisted = LocalVerificationService(database).open_project()
    assert [decision.answer for decision in persisted.decisions] == ['accept']
    assert persisted.property_spec.status == 'approved'


def test_tui_url_uses_configured_mcp_service(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Use the configured URL branch over in-process HTTP, without network access."""
    service = LocalVerificationService(tmp_path / 'remote.sqlite3')
    unused_database = tmp_path / 'unused.sqlite3'
    server = create_mcp_server(service)
    monkeypatch.setattr(fastmcp, 'Client', partial(_connect_to_test_server, server))
    monkeypatch.setattr(DuplicateRemovalApp, 'run_async', _accept_in_terminal)

    cli.main(['tui', '--url', _TEST_URL, '--database', str(unused_database)])

    assert [decision.answer for decision in service.get_state().decisions] == ['accept']
    assert not unused_database.exists()
