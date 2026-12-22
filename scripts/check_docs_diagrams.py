"""Check that published pages embed every local Mermaid diagram."""

import sys
from html.parser import HTMLParser
from math import isfinite
from pathlib import Path, PurePosixPath
from typing import override
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree as ET

_DIAGRAMS = PurePosixPath('assets/diagrams')
_DOCS = Path('docs-site/docs')
_SITE = Path('docs-site/site')
_PREVIEW_HOST = 'docs.invalid'
_PREVIEW_PREFIX = PurePosixPath('/project')
_PREVIEW_BASE = f'https://{_PREVIEW_HOST}{_PREVIEW_PREFIX}/'
_SVG_TAG = '{http://www.w3.org/2000/svg}svg'


class _ImageSources(HTMLParser):
    """Collect actual image links, excluding unrelated HTML attributes."""

    def __init__(self) -> None:
        super().__init__()
        self.sources: set[str] = set()
        self.has_base = False

    @override
    def handle_starttag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> None:
        if tag == 'base' and 'href' in dict(attrs):
            self.has_base = True
        if tag == 'img':
            source = dict(attrs).get('src')
            if source:
                self.sources.add(source)


def _embedded_diagrams(site: Path) -> set[str]:
    embedded: set[str] = set()
    for page in site.rglob('*.html'):
        images = _ImageSources()
        images.feed(page.read_text(encoding='utf-8'))
        if images.has_base:
            sys.exit(f'Unexpected base URL in {page.relative_to(site)}')
        page_url = urljoin(_PREVIEW_BASE, page.relative_to(site).as_posix())
        embedded.update(_relative_diagrams(page_url, images.sources))
    return embedded


def _relative_diagrams(
    page_url: str,
    sources: set[str],
) -> set[str]:
    directory = _PREVIEW_PREFIX / _DIAGRAMS
    embedded: set[str] = set()
    for source in sources:
        path = _local_image_path(page_url, source)
        if path is not None and path.parent == directory and path.suffix == '.svg':
            embedded.add(path.name)
    return embedded


def _local_image_path(page_url: str, source: str) -> PurePosixPath | None:
    raw_url = urlsplit(source)
    if (
        raw_url.scheme
        or source.startswith('/')
        or any(token in raw_url.path for token in ('//', '\\', '%'))
    ):
        return None
    url = urlsplit(urljoin(page_url, source))
    if url.scheme != 'https' or url.netloc != _PREVIEW_HOST:
        return None
    return PurePosixPath(url.path)


def _has_canvas(viewbox: str) -> bool:
    coordinates = viewbox.replace(',', ' ').split()
    try:
        left, top, width, height = map(float, coordinates)
    except ValueError:
        return False
    if not all(map(isfinite, (left, top, width, height))):
        return False
    return width > 0 and height > 0


def _check_published(source: Path, published: Path, embedded: set[str]) -> None:
    image = published / source.with_suffix('.svg').name
    published_source = published / source.name
    if published_source.read_bytes() != source.read_bytes():
        sys.exit(f'Published Mermaid source differs: {source.name}')
    if image.name not in embedded:
        sys.exit(f'No page embeds this local diagram: {image.name}')
    encoded = image.read_bytes()
    if encoded != source.with_suffix('.svg').read_bytes():
        sys.exit(f'Published SVG differs: {image.name}')
    markup = encoded.decode('utf-8')
    if '<!DOCTYPE' in markup:
        sys.exit(f'XML type declarations are not allowed in diagrams: {image.name}')
    svg = ET.fromstring(markup)  # noqa: S314 - UTF-8 input without a document type.
    if svg.tag != _SVG_TAG or not _has_canvas(svg.get('viewBox', '')):
        sys.exit(f'Missing SVG canvas: {image.name}')


def main() -> None:
    """Check source publication, SVG presence and actual relative image paths."""
    sources = sorted((_DOCS / _DIAGRAMS).glob('*.mmd'))
    if not sources:
        sys.exit('No Mermaid sources found.')
    published = (_SITE / _DIAGRAMS).resolve()
    embedded = _embedded_diagrams(_SITE)
    for source in sources:
        _check_published(source, published, embedded)
    sys.stdout.write(f'Checked {len(sources)} locally embedded diagrams.\n')


if __name__ == '__main__':
    main()
