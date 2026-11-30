"""Refresh the public bibliography from the local Better BibTeX export."""

# Messages identify invalid fields or records in a local export.
# ruff: noqa: TRY003

import argparse
import re
import sys
import tempfile
from contextlib import closing
from http import HTTPStatus
from http.client import HTTPConnection, HTTPException
from pathlib import Path

_BIB = Path(__file__).resolve().parents[1] / 'docs/research/literature/references.bib'
_ZOTERO_PORT = 23119
_EXPORT = '/better-bibtex/collection?/1/FVVFX8MW.biblatex&exportNotes=false'
_ENTRY = re.compile(r'@\w+\{([^,\s]+),')
_FIELD = re.compile(r'  ([a-z][a-z0-9]*) = \{(.+)\}(,?)')
_TEX_TOKEN = re.compile(r'\\.|[{}]')
_PRIVATE = frozenset(('abstract', 'annotation', 'file', 'keywords', 'note'))
_PUBLIC = frozenset(
    (
        'address',
        'author',
        'booktitle',
        'chapter',
        'date',
        'doi',
        'edition',
        'editor',
        'eprint',
        'eprinttype',
        'institution',
        'isbn',
        'issn',
        'issue',
        'journaltitle',
        'langid',
        'language',
        'location',
        'month',
        'number',
        'organization',
        'pages',
        'publisher',
        'pubstate',
        'series',
        'subtitle',
        'title',
        'type',
        'url',
        'urldate',
        'version',
        'volume',
        'year',
    ),
)


def _canonical_url(link: str, fields: dict[str, str]) -> bool:
    doi = fields.get('doi', '').casefold()
    doi_links = {f'https://doi.org/{doi}', f'https://dx.doi.org/{doi}'}
    if link.casefold() in doi_links and re.fullmatch(r'10\.\d{4,9}/[^\s{}?#\\]+', doi):
        return True
    eprint = fields.get('eprint', '')
    if (
        fields.get('eprinttype', '').casefold() == 'arxiv'
        and link == f'https://arxiv.org/abs/{eprint}'
    ):
        return re.fullmatch(r'\d{4}\.\d{4,5}(?:v\d+)?', eprint) is not None
    return re.fullmatch(r'https://ntrs\.nasa\.gov/citations/\d+', link) is not None


def _field(line: str, *, has_next: bool) -> tuple[str, str]:
    match = _FIELD.fullmatch(line)
    if not match or bool(match[3]) != has_next:
        raise ValueError('Unexpected Better BibLaTeX field format')
    depth = 0
    for token in _TEX_TOKEN.finditer(match[2]):
        depth += (token[0] == '{') - (token[0] == '}')
        if depth < 0:
            break
    if depth:
        raise ValueError('Unbalanced Better BibLaTeX field')
    return match[1], match[2]


def _public_fields(lines: list[str]) -> list[str]:
    fields: dict[str, str] = {}
    for index, line in enumerate(lines, start=1):
        name, bib_text = _field(line, has_next=index < len(lines))
        if name in _PRIVATE:
            continue
        if name not in _PUBLIC or name in fields:
            raise ValueError(f'Unexpected or duplicate export field: {name}')
        fields[name] = bib_text
    if not _canonical_url(fields.get('url', ''), fields):
        fields.pop('url', None)
    return [f'  {name} = {{{bib_text}}}' for name, bib_text in fields.items()]


def _entry(raw: str) -> tuple[str, str]:
    lines = raw.splitlines()
    header = next(iter(lines), '')
    match = _ENTRY.fullmatch(header)
    if match is None or lines[-1] != '}':
        raise ValueError('Unexpected Better BibLaTeX entry format')
    fields = _public_fields(lines[1:-1])
    if not fields:
        raise ValueError(f'Empty public Zotero entry: {match[1]}')
    body = ',\n'.join(fields)
    return match[1], f'{header}\n{body}\n}}'


def public_bibliography(raw: str) -> str:
    """Keep only public fields in the local plugin's line-oriented export.

    Raises:
        ValueError: The export is empty, malformed, or needs manual review.
    """
    # shortcut: reads canonical plugin output, use a parser for arbitrary BibLaTeX.
    if not raw.strip():
        raise ValueError('Empty Zotero export')
    entries: dict[str, str] = {}
    for raw_entry in raw.replace('\r\n', '\n').strip().split('\n\n'):
        key, rendered = _entry(raw_entry)
        if key in entries:
            raise ValueError(f'Duplicate Zotero entry: {key}')
        entries[key] = rendered
    bibliography = '\n\n'.join(entries.values())
    return f'{bibliography}\n'


def _sync() -> None:
    with closing(HTTPConnection('127.0.0.1', _ZOTERO_PORT, timeout=10)) as connection:
        connection.request('GET', _EXPORT)
        response = connection.getresponse()
        if response.status != HTTPStatus.OK:
            raise ValueError(f'Zotero export failed: HTTP {response.status}')
        public = public_bibliography(response.read().decode())
    if _BIB.is_file() and _BIB.read_text(encoding='utf-8') == public:
        return
    with tempfile.TemporaryDirectory(dir=_BIB.parent) as directory:
        candidate = Path(directory) / _BIB.name
        candidate.write_text(public, encoding='utf-8', newline='\n')
        candidate.replace(_BIB)


def main() -> None:
    """Check the tracked export or refresh it from Zotero."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('check', 'sync'))
    args = parser.parse_args()
    if args.command == 'sync':
        _sync()
        return
    published = _BIB.read_text(encoding='utf-8')
    if public_bibliography(published) != published:
        parser.exit(1, 'Unexpected content in tracked Zotero export\n')


if __name__ == '__main__':
    try:
        main()
    except (HTTPException, OSError, ValueError) as error:
        sys.exit(str(error))
