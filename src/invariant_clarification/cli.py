"""Launch the loopback MCP listener or its terminal client."""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fastmcp import FastMCP
    from fastmcp.client.transports import ClientTransport

    from invariant_clarification.tui import DuplicateRemovalApp, McpVerificationClient

_DEFAULT_HOST = '127.0.0.1'
_DEFAULT_PORT = 8000
_DEFAULT_DATABASE = 'invariant.sqlite3'
_DEFAULT_EXPERIMENT_DATABASE = (
    Path.home() / '.local' / 'state' / 'invariant-clarifier' / 'experiment.sqlite3'
)


def _add_experiment_arguments(command: argparse.ArgumentParser) -> None:
    command.add_argument('--bundle', type=Path)
    command.add_argument(
        '--database',
        default=_DEFAULT_EXPERIMENT_DATABASE,
        type=Path,
    )
    command.add_argument('--projection-root', type=Path)
    command.add_argument('--session-id')
    command.add_argument('--mode', choices=('D',), default='D')
    command.add_argument(
        '--strategy',
        choices=('D0', 'D1', 'D2'),
        default='D0',
    )


def _add_storage_arguments(command: argparse.ArgumentParser) -> None:
    command.add_argument('--database', default=_DEFAULT_DATABASE)
    command.add_argument(
        '--project-root',
        help='Enable managed artifact projections in this Git workspace.',
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description='Run the invariant clarification application.',
    )
    commands = parser.add_subparsers(dest='command', required=True)

    serve = commands.add_parser('serve', help='Run the MCP server.')
    serve.add_argument(
        '--host',
        default=_DEFAULT_HOST,
        help='Bind to a loopback address only (default: %(default)s).',
    )
    serve.add_argument('--port', default=_DEFAULT_PORT, type=int)
    _add_storage_arguments(serve)

    tui = commands.add_parser('tui', help='Run the terminal user interface.')
    _add_storage_arguments(tui)
    tui.add_argument(
        '--url',
        help='Connect to an MCP server URL instead of using the local service.',
    )
    experiment = commands.add_parser(
        'experiment',
        help='Run one participant-driven live experiment session.',
    )
    _add_experiment_arguments(experiment)
    return parser


def _tui_target(args: argparse.Namespace) -> FastMCP | str | ClientTransport:
    if not args.url:
        service = import_module('invariant_clarification.service')
        return service.create_mcp_server(
            service.LocalVerificationService(
                args.database,
                project_root=args.project_root,
            )
        )
    transport = import_module('invariant_clarification.service._loopback')
    return transport.mcp_client_target(args.url)


async def _run_tui(args: argparse.Namespace) -> None:
    # Keep FastMCP unloaded for parser-only commands such as --help.
    from fastmcp import Client  # noqa: PLC0415, WPS433

    terminal = import_module('invariant_clarification.tui')
    adapt: type[McpVerificationClient] = terminal.McpVerificationClient
    app: type[DuplicateRemovalApp] = terminal.DuplicateRemovalApp
    async with Client(_tui_target(args)) as mcp_client:
        await app(adapt.from_fastmcp_client(mcp_client)).run_async()


async def _run_experiment(args: argparse.Namespace) -> None:
    live = import_module('invariant_clarification.live')
    try:
        provider = live.OpenAICompatibleProvider.from_environment()
    except live.ProviderError as error:
        sys.exit(f'Live experiment unavailable: {error}')
    if args.session_id:
        runner = live.LiveExperimentSession.resume(
            args.database, args.session_id, provider
        )
    else:
        if args.bundle is None:
            sys.exit('--bundle is required for a new experiment session')
        projection_root = args.projection_root or Path(f'{args.database}.projection')
        task = live.prepare_task(args.bundle, projection_root)
        runner = live.LiveExperimentSession.start(
            task,
            provider,
            args.database,
            mode=args.mode,
            strategy=args.strategy,
        )
    await (
        import_module('invariant_clarification.live.app')
        .LiveExperimentApp(runner)
        .run_async()
    )


def main(argv: Sequence[str] | None = None) -> None:
    """Launch a server or terminal using the selected storage and transport.

    Args:
        argv: Command-line arguments without the executable name. When omitted,
            ``sys.argv[1:]`` is parsed.
    """
    args = _build_parser().parse_args(argv)

    if args.command == 'serve':
        service = import_module('invariant_clarification.service')
        service.run_mcp_server(
            host=args.host,
            port=args.port,
            database_path=args.database,
            project_root=args.project_root,
        )
        return

    if args.command == 'experiment':
        asyncio.run(_run_experiment(args))
        return
    asyncio.run(_run_tui(args))
