"""Validate paths shared by bundle inventories and agent projections."""

import re
from pathlib import PurePosixPath

_COMPONENT = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_.-]*')
_DEVICE = re.compile(r'(?i)(?:aux|con|nul|prn|com[0-9]|lpt[0-9])(?:\..*)?')


def portable(relative: str) -> bool:
    """Check that a relative path has no platform-dependent component."""
    return all(
        _COMPONENT.fullmatch(part)
        and not part.endswith('.')
        and not _DEVICE.fullmatch(part)
        for part in relative.split('/')
    )


def _add_parents(path: str, names: set[str], folded: dict[str, str]) -> bool:
    for part in PurePosixPath(path).parents:
        spelling = part.as_posix()
        key = spelling.casefold()
        if key in names or folded.setdefault(key, spelling) != spelling:
            return False
    return True


def distinct(paths: list[str]) -> bool:
    """Reject duplicate paths, including case and file/directory conflicts."""
    folded = {path.casefold(): path for path in paths}
    names = set(folded)
    return len(names) == len(paths) and all(
        _add_parents(path, names, folded) for path in paths
    )
