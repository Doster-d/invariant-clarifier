"""Command-line entry points for the invariant clarification application."""

import argparse
import asyncio
from collections.abc import Sequence

from fastmcp import Client as FastMcpClient

from invariant_clarification.service import (
    LocalVerificationService,
    create_mcp_server,
    run_mcp_server,
)
from invariant_clarification.tui import DuplicateRemovalApp, McpVerificationClient

_DEFAULT_HOST = '127.0.0.1'
_DEFAULT_PORT = 8000
_DEFAULT_DATABASE = 'invariant.sqlite3'


def _build_parser() -> argparse.ArgumentParser:
    """Build the command-line argument parser."""
    parser = argparse.ArgumentParser(
        description='Run the invariant clarification application.',
    )
    commands = parser.add_subparsers(dest='command', required=True)

    serve = commands.add_parser('serve', help='Run the MCP server.')
    serve.add_argument('--host', default=_DEFAULT_HOST)
    serve.add_argument('--port', default=_DEFAULT_PORT, type=int)
    serve.add_argument('--database', default=_DEFAULT_DATABASE)
    serve.add_argument(
        '--project-root',
        help='Enable managed artifact projections in this Git workspace.',
    )

    tui = commands.add_parser('tui', help='Run the terminal user interface.')
    tui.add_argument('--database', default=_DEFAULT_DATABASE)
    tui.add_argument(
        '--project-root',
        help='Enable managed artifact projections in this Git workspace.',
    )
    tui.add_argument(
        '--url',
        help='Connect to an MCP server URL instead of using the local service.',
    )
    return parser


async def _run_tui(args: argparse.Namespace) -> None:
    if args.url:
        async with FastMcpClient(args.url) as mcp_client:
            client = McpVerificationClient.from_fastmcp_client(mcp_client)
            await DuplicateRemovalApp(client).run_async()
        return
    if args.project_root is None:
        service = LocalVerificationService(args.database)
    else:
        service = LocalVerificationService(
            args.database,
            project_root=args.project_root,
        )
    server = create_mcp_server(service)
    async with FastMcpClient(server) as mcp_client:
        client = McpVerificationClient.from_fastmcp_client(mcp_client)
        await DuplicateRemovalApp(client).run_async()


def main(argv: Sequence[str] | None = None) -> None:
    """Run the invariant clarification command-line interface.

    Args:
        argv: Command-line arguments without the executable name. When omitted,
            ``sys.argv[1:]`` is parsed.
    """
    args = _build_parser().parse_args(argv)

    if args.command == 'serve':
        if args.project_root is None:
            run_mcp_server(
                host=args.host,
                port=args.port,
                database_path=args.database,
            )
        else:
            run_mcp_server(
                host=args.host,
                port=args.port,
                database_path=args.database,
                project_root=args.project_root,
            )
        return

    asyncio.run(_run_tui(args))
