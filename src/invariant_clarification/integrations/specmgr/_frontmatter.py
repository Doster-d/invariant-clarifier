"""Recognize the narrow scalar frontmatter format native SpecMgr preserves."""

import re
from string import ascii_letters, digits

from invariant_clarification.integrations.specmgr._types import (
    Refusal,
    SpecMgrArtifactError,
)

_NATIVE_FIELDS = frozenset(
    ('classification', 'created', 'id', 'status', 'type', 'updated', 'version')
)
_PLAIN_START = frozenset(ascii_letters + digits)
_PLAIN_CHARS = _PLAIN_START.union(' ._+/:-')
_APOSTROPHE_TOKENS = re.compile("''|'")
_DOUBLE_QUOTE_TOKENS = re.compile(r'\\.|["\\]')


def _is_scalar(scalar: str) -> bool:
    if not scalar:
        return False
    first = scalar[0]
    if first not in {"'", '"'}:
        return first in _PLAIN_START and all(char in _PLAIN_CHARS for char in scalar)
    if len(scalar) == 1 or scalar[-1] != first:
        return False
    tokens = _APOSTROPHE_TOKENS if first == "'" else _DOUBLE_QUOTE_TOKENS
    # Scan only the interior: all quote and escape tokens must be pairs.
    for token in tokens.finditer(scalar, 1, len(scalar) - 1):
        if token.end() == token.start() + 1:
            return False
    return True


def frontmatter_fields(header: str) -> dict[str, str]:
    """Reject non-native, repeated and non-scalar YAML keys before a rewrite."""
    fields: dict[str, str] = {}
    for line in header.splitlines():
        key, _, scalar_text = line.partition(': ')
        if key not in _NATIVE_FIELDS or key in fields or not _is_scalar(scalar_text):
            raise SpecMgrArtifactError(Refusal.HEADER)
        fields[key] = scalar_text.strip('\'"')
    return fields
