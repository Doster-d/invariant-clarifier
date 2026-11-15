"""Check that the installed package exposes its typing marker."""

from importlib.resources import files


def test_package_contains_typing_marker() -> None:
    """Keep the source layout and package data usable after installation."""
    assert files('invariant_clarification').joinpath('py.typed').is_file()
