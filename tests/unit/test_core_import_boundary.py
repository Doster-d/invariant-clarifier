"""Keep the deterministic core independent from application adapters."""

import ast
import subprocess
import sys
from collections.abc import Iterator
from importlib.util import resolve_name
from pathlib import Path
from types import MappingProxyType

import pytest

_PACKAGE = 'invariant_clarification'
_CORE = Path(__file__).resolve().parents[2] / 'src' / _PACKAGE
_ALLOWED = MappingProxyType(
    {
        'domain': (f'{_PACKAGE}.domain',),
        'oracle': (f'{_PACKAGE}.domain', f'{_PACKAGE}.oracle', 'cel_expr_python'),
        'session': (f'{_PACKAGE}.domain', f'{_PACKAGE}.oracle', f'{_PACKAGE}.session'),
    }
)
_TRACEABILITY = 'reqstool_python_decorators'
_STDLIB = sys.stdlib_module_names - {'_sqlite3', 'sqlite3'}
_IMPORT_PROBE = r"""
import sys

loaded_at_start = frozenset(sys.modules)

import invariant_clarification.session

forbidden = (
    'invariant_clarification.integrations',
    'invariant_clarification.persistence',
    'invariant_clarification.service',
    'invariant_clarification.tui',
    'fastmcp', 'pydantic', 'sqlalchemy', 'sqlite3', 'textual',
)
new_modules = sys.modules.keys() - loaded_at_start
print('\n'.join(name for name in forbidden if name in new_modules))
"""


def _from_targets(node: ast.ImportFrom, package: str) -> tuple[str, ...]:
    target = resolve_name('.' * node.level + (node.module or ''), package)
    if target == _PACKAGE:
        return tuple(f'{target}.{alias.name}' for alias in node.names)
    return (target,)


def _imports(source: str, package: str) -> Iterator[tuple[int, str]]:
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            yield from ((node.lineno, alias.name) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            yield from (
                (node.lineno, target) for target in _from_targets(node, package)
            )


def _violations(source: str, package: str, layer: str) -> list[tuple[int, str]]:
    allowed = (*_ALLOWED[layer], _TRACEABILITY)
    prefixes = tuple(f'{prefix}.' for prefix in allowed)
    return [
        (line, target)
        for line, target in _imports(source, package)
        if target.partition('.')[0] not in _STDLIB
        and not target.startswith(prefixes)
        and target not in allowed
    ]


def _file_violations(path: Path, layer: str) -> Iterator[str]:
    relative = path.relative_to(_CORE)
    package = '.'.join((_PACKAGE, *relative.parent.parts))
    source = path.read_text(encoding='utf-8')
    return (
        f'{relative}:{line}: {target}'
        for line, target in _violations(source, package, layer)
    )


@pytest.mark.parametrize('layer', tuple(_ALLOWED))
def test_core_import_boundaries(layer: str) -> None:
    """Check all static imports, including imports under type-checking guards."""
    sources = tuple((_CORE / layer).rglob('*.py'))
    assert sources, f'no source files in core layer {layer}'
    failures = [detail for path in sources for detail in _file_violations(path, layer)]
    assert not failures, '\n'.join(failures)


def test_core_imports_do_not_load_adapters() -> None:
    """Include dependencies loaded transitively by the root package facade."""
    completed = subprocess.run(  # noqa: S603 - fixed interpreter and local script
        (sys.executable, '-I', '-c', _IMPORT_PROBE),
        check=True,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert not completed.stdout.strip(), completed.stdout


@pytest.mark.parametrize(
    ('statement', 'dependency'),
    [
        ('import sqlalchemy', 'sqlalchemy'),
        ('from sqlite3 import connect', 'sqlite3'),
        ('from .. import service', f'{_PACKAGE}.service'),
        ('from invariant_clarification.tui import client', f'{_PACKAGE}.tui'),
        ('from ..oracle import evaluator', f'{_PACKAGE}.oracle'),
    ],
)
def test_invalid_core_import(
    statement: str,
    dependency: str,
) -> None:
    """Detect prohibited imports without inserting them into production code."""
    assert _violations(statement, f'{_PACKAGE}.domain', 'domain') == [(1, dependency)]
