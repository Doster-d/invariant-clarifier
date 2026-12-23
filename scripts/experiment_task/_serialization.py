"""Strict UTF-8 metadata decoding with private-safe diagnostics."""

from __future__ import annotations

import json
import math
from contextlib import closing
from typing import NoReturn, override

import yaml

# Explicitly tagged invalid timestamps can raise AttributeError in PyYAML.
_YAML_SCALAR_ERRORS = (LookupError, ArithmeticError, TypeError, AttributeError)


class MetadataError(ValueError):
    """The bundle metadata violates the format contract."""


def fail(reason: str) -> NoReturn:
    """Raise a diagnostic containing only a caller-supplied static reason."""
    raise MetadataError(reason) from None


class _StrictYamlLoader(yaml.SafeLoader):
    @override
    def compose_node(
        self,
        parent: yaml.Node | None,
        index: yaml.Node | int | None,
    ) -> yaml.Node:
        if self.check_event(yaml.AliasEvent):
            fail('invalid serialization: YAML aliases are not allowed')
        return super().compose_node(parent, index)

    @override
    def construct_mapping(
        self,
        node: yaml.Node,
        deep: bool = False,
    ) -> dict[str, object]:
        fields: dict[str, object] = {}
        for key, entry in self.construct_pairs(node, deep=deep):
            if not isinstance(key, str) or key in fields:
                fail('invalid serialization: YAML keys must be distinct strings')
            fields[key] = entry
        return fields

    def close(self) -> None:
        self.dispose()


def load_yaml(raw: bytes) -> object:
    """Parse one UTF-8 YAML document with no aliases or duplicate keys."""
    try:
        with closing(_StrictYamlLoader(raw.decode('utf-8'))) as loader:
            return loader.get_single_data()
    except MetadataError:
        raise
    except (yaml.YAMLError, ValueError, RecursionError):
        fail('invalid serialization: expected strict UTF-8 YAML')
    except _YAML_SCALAR_ERRORS:
        fail('invalid serialization: malformed YAML scalar or tag')


def _json_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields: dict[str, object] = {}
    for key, entry in pairs:
        if key in fields:
            fail('invalid serialization: duplicate JSON member')
        fields[key] = entry
    return fields


def _finite_json_float(token: str) -> float:
    number = float(token)
    if not math.isfinite(number):
        fail('invalid serialization: non-finite JSON number')
    return number


def load_json(raw: bytes) -> object:
    """Parse UTF-8 JSON, rejecting duplicate members and non-finite numbers."""
    try:
        return json.loads(
            raw.decode('utf-8'),
            object_pairs_hook=_json_pairs,
            parse_float=_finite_json_float,
            parse_constant=_finite_json_float,
        )
    except MetadataError:
        raise
    except (ValueError, RecursionError):
        fail('invalid serialization: expected strict UTF-8 JSON')
