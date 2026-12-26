"""Command line interface for research tooling."""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence
from pathlib import Path

from invariant_clarification.live import (
    LiveClarificationApp,
    OmpProvider,
    OpenAICompatibleProvider,
    ProviderError,
)
from invariant_clarification_experiments.live import LiveExperimentSession, prepare_task
from invariant_clarification_experiments.task.__main__ import main as task_main

_DEFAULT_DATABASE = (
    Path.home() / '.local' / 'state' / 'invariant-clarifier' / 'experiment.sqlite3'
)


def _add_run_arguments(command: argparse.ArgumentParser) -> None:
    command.add_argument('--bundle', type=Path)
    command.add_argument('--database', default=_DEFAULT_DATABASE, type=Path)
    command.add_argument('--projection-root', type=Path)
    command.add_argument('--session-id')
    command.add_argument('--mode', choices=('D',), default='D')
    command.add_argument('--strategy', choices=('D0', 'D1', 'D2'), default='D0')
    command.add_argument(
        '--llm-provider',
        choices=('openai-compatible', 'omp'),
        default='openai-compatible',
        help='Use the direct provider or the local OMP runtime.',
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog='ic-experiment')
    subparsers = parser.add_subparsers(dest='command', required=True)
    task_parser = subparsers.add_parser('task', help='prepare experiment task bundles')
    task_parser.add_argument('args', nargs=argparse.REMAINDER)
    run_parser = subparsers.add_parser('run', help='run one participant experiment')
    _add_run_arguments(run_parser)
    return parser


def _run(args: argparse.Namespace) -> None:
    try:
        provider = (
            OmpProvider.from_environment()
            if args.llm_provider == 'omp'
            else OpenAICompatibleProvider.from_environment()
        )
    except ProviderError as error:
        sys.exit(f'Live experiment unavailable: {error}')
    if args.session_id:
        runner = LiveExperimentSession.resume(args.database, args.session_id, provider)
    else:
        if args.bundle is None:
            sys.exit('--bundle is required for a new experiment session')
        projection_root = args.projection_root or Path(f'{args.database}.projection')
        task = prepare_task(args.bundle, projection_root)
        runner = LiveExperimentSession.start(
            task,
            provider,
            args.database,
            mode=args.mode,
            strategy=args.strategy,
        )
    asyncio.run(LiveClarificationApp(runner).run_async())


def main(argv: Sequence[str] | None = None) -> int:
    """Run a research command."""
    args = _parser().parse_args(argv)
    if args.command == 'task':
        return task_main(args.args)
    _run(args)
    return 0


if __name__ == '__main__':
    sys.exit(main())
