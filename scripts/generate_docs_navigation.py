"""Generate the Zensical navigation from the documentation outline."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

OUTLINE_PATH = Path('docs-site/docs-outline.yaml')
SUMMARY_PATH = Path('docs-site/docs/SUMMARY.md')
type OutlineEntry = dict[str, object]
type ValidatedEntry = tuple[str, str, list[OutlineEntry]]


def _page_path(outline_entry: OutlineEntry, prefix: str, level: int) -> str:
    """Return the documentation path for one outline entry."""
    entry_id = str(outline_entry['id'])
    children = outline_entry.get('pages', [])
    is_section = level == 0 or bool(children)
    suffix = '/index.md' if is_section else '.md'
    return f'{prefix}{entry_id}{suffix}'


def _validated_entry(outline_entry: OutlineEntry) -> ValidatedEntry:
    """Validate and return one outline entry."""
    entry_id = outline_entry.get('id')
    title = outline_entry.get('title')
    children = outline_entry.get('pages', [])
    if not isinstance(entry_id, str) or not entry_id:
        sys.exit('Documentation entry id must be a non-empty string')
    if not isinstance(title, str) or not title:
        sys.exit(f'Documentation title is invalid: {entry_id}')
    if not isinstance(children, list) or not all(
        isinstance(child, dict) for child in children
    ):
        sys.exit(f'Documentation pages are invalid: {entry_id}')
    return entry_id, title, children


def _render_entry(outline_entry: OutlineEntry, prefix: str, level: int) -> list[str]:
    """Render one outline entry and its children."""
    entry_id, title, children = _validated_entry(outline_entry)
    path = _page_path(outline_entry, prefix, level)
    indentation = '  ' * level
    if children:
        return [
            f'{indentation}- {title}',
            f'{indentation}  - [{title}]({path})',
            *_navigation(children, f'{prefix}{entry_id}/', level + 1),
        ]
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
    """Render the complete navigation file."""
    outline = yaml.safe_load(OUTLINE_PATH.read_text(encoding='utf-8'))
    sections = outline.get('sections') if isinstance(outline, dict) else None
    if not isinstance(sections, list):
        sys.exit('Documentation outline must contain a sections list')
    if not all(isinstance(section, dict) for section in sections):
        sys.exit('Documentation sections must be mappings')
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
        current = SUMMARY_PATH.read_text(encoding='utf-8')
        if current != rendered:
            sys.exit(f'Generated navigation is stale: {SUMMARY_PATH}')
        return
    SUMMARY_PATH.write_text(rendered, encoding='utf-8')


def main() -> None:
    """Run the documentation navigation generator."""
    parser = argparse.ArgumentParser()
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    _write_or_check(check=args.check)


if __name__ == '__main__':
    main()
