"""Validate protected task bundles or build one role-specific projection."""

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Never, override

from invariant_clarification_experiments.task.files import load_bundle, project
from invariant_clarification_experiments.task.inventory import BundleError
from invariant_clarification_experiments.task.metadata import MetadataError, models


class _Parser(argparse.ArgumentParser):
    @override
    def error(self, message: str) -> Never:
        """Do not echo arguments that can contain protected identifiers."""
        self.print_usage(sys.stderr)
        self.exit(2, 'Invalid preparation command or arguments\n')


def _arguments(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = _Parser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('schemas', help='print the versioned metadata JSON Schemas')
    validate = commands.add_parser(
        'validate', help='check the bundle without writing files'
    )
    validate.add_argument('bundle', type=Path)
    projection = commands.add_parser(
        'project', help='create a new role-specific directory'
    )
    projection.add_argument('bundle', type=Path)
    projection.add_argument('role', choices=('agent', 'developer', 'evaluator'))
    projection.add_argument('destination', type=Path)
    return parser.parse_args(argv)


def _validate_or_project(args: argparse.Namespace) -> None:
    bundle = load_bundle(args.bundle)
    if args.command == 'project':
        project(bundle, args.role, args.destination)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command without printing protected identifiers or content."""
    args = _arguments(argv)
    if args.command == 'schemas':
        schemas = {model.__name__: model.model_json_schema() for model in models()}
        sys.stdout.write(f'{json.dumps(schemas, indent=2)}\n')
        return 0
    try:
        _validate_or_project(args)
    except BundleError as error:
        sys.stderr.write(f'Invalid experiment bundle: {error}\n')
        return 1
    except MetadataError:
        sys.stderr.write('Invalid experiment bundle metadata or references\n')
        return 1
    except (OSError, UnicodeError, RecursionError):
        sys.stderr.write('Cannot read the bundle or create the projection safely\n')
        return 1
    sys.stdout.write('Experiment bundle validated\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
