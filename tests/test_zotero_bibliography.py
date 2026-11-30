"""Test the public Zotero bibliography export."""

import runpy
from pathlib import Path

import pytest

_sanitize = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / 'scripts/zotero_bibliography.py'),
)['public_bibliography']


def test_export_excludes_private_fields() -> None:
    """Keep a new citation without its attachment, notes, or private tags."""
    raw = (
        '@article{newStudy,\n'
        '  title = {New Study},\n'
        '  file = {/home/user/private.pdf},\n'
        '  keywords = {Private tag},\n'
        '  note = {Private note},\n'
        '  annotation = {Private annotation},\n'
        '  abstract = {Long abstract}\n'
        '}\n'
    )

    assert _sanitize(raw) == '@article{newStudy,\n  title = {New Study}\n}\n'


@pytest.mark.parametrize(
    'link',
    [
        'file:///private.pdf',
        'https://127.1/private',
        'https://publisher.example/private/secret',
        'https://doi.org/10.1234/report?token=secret',
    ],
)
def test_export_omits_unapproved_urls(link: str) -> None:
    """Omit links that are not stable citation URLs."""
    published = '@article{study,\n  doi = {10.1234/report}\n}\n'
    raw = f'@article{{study,\n  doi = {{10.1234/report}},\n  url = {{{link}}}\n}}\n'
    assert _sanitize(raw) == published


def test_export_preserves_link_and_nested_title() -> None:
    """Keep a canonical citation URL and nested BibLaTeX groups."""
    raw = (
        '@article{study,\n'
        '  title = {{API} Contracts},\n'
        '  doi = {10.1234/report},\n'
        '  url = {https://doi.org/10.1234/report}\n'
        '}\n'
    )
    assert _sanitize(raw) == raw


def test_export_rejects_two_fields_on_one_line() -> None:
    """Do not copy a private field hidden on the same line as a title."""
    raw = '@article{study,\n  title = {Study}, file = {/home/user/private.pdf}\n}\n'
    with pytest.raises(ValueError, match='Unbalanced Better BibLaTeX field'):
        _sanitize(raw)
