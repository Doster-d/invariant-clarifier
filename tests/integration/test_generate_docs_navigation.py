"""Exercise the navigation script against disposable documentation trees."""

import runpy
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / 'scripts/generate_docs_navigation.py'
_generate = runpy.run_path(str(_SCRIPT))['main']


@pytest.mark.parametrize(
    ('outline', 'arguments', 'message'),
    [
        pytest.param(
            'sections:\n'
            '  - id: guide\n'
            '    title: Guide\n'
            '    pages:\n'
            '      - id: install\n'
            '        title: Install\n'
            '        pages: {}\n',
            (),
            'Documentation pages are invalid: install',
            id='invalid-nested-pages',
        ),
        pytest.param(
            'sections: [{id: guide, title: Guide}]\n',
            ('--check',),
            'Generated navigation is stale',
            id='stale-check',
        ),
    ],
)
def test_navigation_failure_preserves_summary(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    outline: str,
    arguments: tuple[str, ...],
    message: str,
) -> None:
    """Reject invalid or stale input without exiting or overwriting user work."""
    summary = tmp_path / 'docs-site/docs/SUMMARY.md'
    summary.parent.mkdir(parents=True)
    old_summary = b'# Hand-edited navigation\n'
    summary.write_bytes(old_summary)
    (tmp_path / 'docs-site/docs-outline.yaml').write_text(outline, encoding='utf-8')
    monkeypatch.chdir(tmp_path)

    with pytest.raises(ValueError, match=message):
        _generate(arguments)

    assert summary.read_bytes() == old_summary


def test_check_preserves_nested_navigation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep nested page links relative to their section and check without writing."""
    summary = tmp_path / 'docs-site/docs/SUMMARY.md'
    summary.parent.mkdir(parents=True)
    (tmp_path / 'docs-site/docs-outline.yaml').write_text(
        'sections:\n'
        '  - id: guide\n'
        '    title: Guide\n'
        '    pages: [{id: install, title: Installation}]\n'
        '  - {id: reference, title: Reference}\n',
        encoding='utf-8',
    )
    monkeypatch.chdir(tmp_path)
    _generate(())
    assert summary.read_text(encoding='utf-8').splitlines()[-4:] == [
        '- Guide',
        '  - [Guide](guide/index.md)',
        '  - [Installation](guide/install.md)',
        '- [Reference](reference/index.md)',
    ]

    before = summary.stat()
    _generate(('--check',))
    after = summary.stat()
    assert (after.st_ino, after.st_mtime_ns) == (before.st_ino, before.st_mtime_ns)
