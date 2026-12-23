"""Locate canonical authority sections without rendering or rewriting Markdown."""

import re
from itertools import pairwise

from markdown_it import MarkdownIt
from markdown_it.token import Token

_MARKDOWN = MarkdownIt('commonmark')
_ATX_HEADING = re.compile(r'^ {0,3}#{1,6}(?=[ \t]|$)')

type _HeadingMap = dict[int, tuple[str, str]]


def authority_section(markdown: str, heading: str) -> str | None:
    """Find one canonical top-level section and return its exact source body."""
    headings = _top_level_headings(_MARKDOWN.parse(markdown))
    start = _canonical_start(headings, heading)
    lines = markdown.split('\n')
    if start is None or lines[start] != heading:
        return None
    stop = _section_end(lines, start, headings)
    if stop is None:
        return None
    section = '\n'.join(lines[start:stop]).removeprefix(heading)
    return f'{section}\n' if stop < len(lines) else section


def _top_level_headings(tokens: list[Token]) -> _HeadingMap:
    return {
        block.require_map()[0]: (block.tag, inline.content)
        for block, inline in pairwise(tokens)
        if block.type == 'heading_open' and block.level == 0
    }


def _canonical_start(headings: _HeadingMap, heading: str) -> int | None:
    title = ('h2', heading.removeprefix('## '))
    matches = [line for line, label in headings.items() if label == title]
    return matches[0] if len(matches) == 1 else None


def _section_end(lines: list[str], start: int, headings: _HeadingMap) -> int | None:
    for number, line in enumerate(lines):
        if number <= start:
            continue
        if number in headings:
            return number
        if _ATX_HEADING.match(line):
            # Reject an apparent ATX boundary that is not a top-level heading.
            return None
    return len(lines)
