"""Check typing data and headless command startup in the installed package."""

import runpy
import sys
from importlib.resources import as_file, files

import pytest


def test_package_contains_typing_marker() -> None:
    """Keep the source layout and package data usable after installation."""
    assert files('invariant_clarification').joinpath('py.typed').is_file()


def test_serve_help_without_runtime_imports(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Display installed CLI help and loopback limits without runtime imports."""
    for module_name in ('fastmcp', 'textual', 'invariant_clarification.tui'):
        monkeypatch.setitem(sys.modules, module_name, None)

    with as_file(files('invariant_clarification').joinpath('cli.py')) as source_path:
        entrypoint = runpy.run_path(str(source_path))['main']
    with pytest.raises(SystemExit) as exited:
        entrypoint(['serve', '--help'])

    assert exited.value.code == 0
    help_text = capsys.readouterr().out
    assert '--database' in help_text
    assert '--host' in help_text
    assert 'loopback' in help_text
