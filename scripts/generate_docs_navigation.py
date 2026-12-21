"""Generate the Zensical navigation from the documentation outline."""

from __future__ import annotations

import argparse
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from shutil import copymode

import yaml

OUTLINE_PATH = Path('docs-site/docs-outline.yaml')
SUMMARY_PATH = Path('docs-site/docs/SUMMARY.md')
type OutlineEntry = dict[str, object]
type ValidatedEntry = tuple[str, str, list[OutlineEntry]]


class NavigationError(ValueError):
    """Report an invalid outline or stale generated navigation."""


def _validated_entry(outline_entry: OutlineEntry) -> ValidatedEntry:
    """Validate and return one outline entry."""
    entry_id = outline_entry.get('id')
    title = outline_entry.get('title')
    children = outline_entry.get('pages', [])
    if not isinstance(entry_id, str) or not entry_id:
        message = 'Documentation entry id must be a non-empty string'
        raise NavigationError(message)
    if not isinstance(title, str) or not title:
        message = f'Documentation title is invalid: {entry_id}'
        raise NavigationError(message)
    if not isinstance(children, list) or not all(
        isinstance(child, dict) for child in children
    ):
        message = f'Documentation pages are invalid: {entry_id}'
        raise NavigationError(message)
    return entry_id, title, children


def _render_entry(outline_entry: OutlineEntry, prefix: str, level: int) -> list[str]:
    """Render one outline entry and its children."""
    entry_id, title, children = _validated_entry(outline_entry)
    path = f'{prefix}{entry_id}'
    indentation = '  ' * level
    if children:
        return [
            f'{indentation}- {title}',
            f'{indentation}  - [{title}]({path}/index.md)',
            *_navigation(children, f'{path}/', level + 1),
        ]
    if outline_entry.get('generated_directory') is True:
        path = f'{path}/'
    else:
        path += '.md' if level else '/index.md'
    return [f'{indentation}- [{title}]({path})']


def _navigation(
    outline_entries: list[OutlineEntry], prefix: str = '', level: int = 0
) -> list[str]:
    """Render outline entries with two spaces per navigation level."""
    lines: list[str] = []
    for outline_entry in outline_entries:
        lines.extend(_render_entry(outline_entry, prefix, level))
    return lines


def _render() -> str:
    """Validate the outline before formatting a complete, newline-terminated summary."""
    outline = yaml.safe_load(OUTLINE_PATH.read_text(encoding='utf-8'))
    sections = outline.get('sections') if isinstance(outline, dict) else None
    if not isinstance(sections, list):
        message = 'Documentation outline must contain a sections list'
        raise NavigationError(message)
    if not all(isinstance(section, dict) for section in sections):
        message = 'Documentation sections must be mappings'
        raise NavigationError(message)
    lines = [
        '# Навигация (генерируется из docs-outline.yaml; редактируй outline)',
        '',
        '- [Главная](index.md)',
        *_navigation(sections),
    ]
    output = '\n'.join(lines)
    return f'{output}\n'


def _write_or_check(*, check: bool) -> None:
    """Write the navigation or fail when the committed file is stale."""
    rendered = _render()
    if check:
        if SUMMARY_PATH.read_text(encoding='utf-8') != rendered:
            message = f'Generated navigation is stale: {SUMMARY_PATH}'
            raise NavigationError(message)
        return
    summary = SUMMARY_PATH.resolve()
    with tempfile.TemporaryDirectory(dir=summary.parent) as directory:
        candidate = Path(directory) / summary.name
        candidate.write_text(rendered, encoding='utf-8')
        if summary.exists():
            copymode(summary, candidate)
        candidate.replace(summary)


def main(argv: Sequence[str] | None = None) -> None:
    """Run the documentation navigation generator."""
    parser = argparse.ArgumentParser()
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args(argv)
    _write_or_check(check=args.check)


if __name__ == '__main__':
    try:
        main()
    except NavigationError as error:
        sys.exit(str(error))
