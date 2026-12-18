"""Verify command-line parser and dispatch behavior."""

# flake8: noqa: WPS213, WPS226
from typing import Any

from invariant_clarification import cli


def test_serve_dispatches_parsed_options(monkeypatch: Any) -> None:
    """Pass serve options to the MCP server runner."""
    database = 'state.sqlite3'
    calls: dict[str, object] = {}

    def fake_run_mcp_server(  # noqa: WPS430
        *,
        host: str,
        port: int,
        database_path: str,
    ) -> None:
        calls.update(
            host=host,
            port=port,
            database_path=database_path,
        )

    monkeypatch.setattr(cli, 'run_mcp_server', fake_run_mcp_server)

    cli.main(
        [
            'serve',
            '--host',
            '127.0.0.2',
            '--port',
            '9000',
            '--database',
            database,
        ],
    )

    assert calls == {
        'host': '127.0.0.2',
        'port': 9000,
        'database_path': database,
    }


def test_tui_dispatches_database_through_in_process_mcp(  # noqa: C901
    monkeypatch: Any,
) -> None:
    """Build the local TUI through an in-process MCP server."""
    database = 'state.sqlite3'
    calls: list[object] = []
    service = object()
    server = object()
    mcp_client = object()
    tui_client = object()

    def fake_service(received_database: str) -> object:  # noqa: WPS430
        calls.append(('service', received_database))
        return service

    def fake_server(received_service: object) -> object:  # noqa: WPS430
        calls.append(('server', received_service))
        return server

    class FakeFastMcpClient:  # noqa: WPS431
        def __init__(self, received_server: object) -> None:
            calls.append(('mcp', received_server))

        async def __aenter__(self) -> object:
            return mcp_client

        async def __aexit__(self, *args: object) -> None:
            calls.append('close_mcp')

    def fake_from_fastmcp_client(received_client: object) -> object:  # noqa: WPS430
        calls.append(('adapter', received_client))
        return tui_client

    class FakeApp:  # noqa: WPS431
        def __init__(self, received_client: object) -> None:
            calls.append(('app', received_client))

        async def run_async(self) -> None:
            calls.append('run_async')

    monkeypatch.setattr(cli, 'LocalVerificationService', fake_service)
    monkeypatch.setattr(cli, 'create_mcp_server', fake_server)
    monkeypatch.setattr(cli, 'FastMcpClient', FakeFastMcpClient)
    monkeypatch.setattr(
        cli.McpVerificationClient,
        'from_fastmcp_client',
        fake_from_fastmcp_client,
    )
    monkeypatch.setattr(cli, 'DuplicateRemovalApp', FakeApp)

    cli.main(['tui', '--database', database])

    assert calls == [
        ('service', database),
        ('server', service),
        ('mcp', server),
        ('adapter', mcp_client),
        ('app', tui_client),
        'run_async',
        'close_mcp',
    ]


def test_tui_dispatches_mcp_url_and_runs_app(  # noqa: C901
    monkeypatch: Any,
) -> None:
    """Build the MCP TUI client for a configured server URL."""
    calls: list[object] = []
    mcp_client = object()
    tui_client = object()

    class FakeFastMcpClient:  # noqa: WPS431
        def __init__(self, url: str) -> None:
            calls.append(('mcp', url))

        async def __aenter__(self) -> object:
            return mcp_client

        async def __aexit__(self, *args: object) -> None:
            calls.append('close_mcp')

    def fake_from_fastmcp_client(received_client: object) -> object:  # noqa: WPS430
        calls.append(('adapter', received_client))
        return tui_client

    class FakeApp:  # noqa: WPS431
        def __init__(self, received_client: object) -> None:
            calls.append(('app', received_client))

        async def run_async(self) -> None:
            calls.append('run_async')

    monkeypatch.setattr(cli, 'FastMcpClient', FakeFastMcpClient)
    monkeypatch.setattr(
        cli.McpVerificationClient,
        'from_fastmcp_client',
        fake_from_fastmcp_client,
    )
    monkeypatch.setattr(cli, 'DuplicateRemovalApp', FakeApp)

    cli.main(['tui', '--url', 'http://example.test/mcp'])

    assert calls == [
        ('mcp', 'http://example.test/mcp'),
        ('adapter', mcp_client),
        ('app', tui_client),
        'run_async',
        'close_mcp',
    ]
