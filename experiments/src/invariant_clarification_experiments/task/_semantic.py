"""Offline Draft 2020-12 validation of observation shape and applicability."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import TYPE_CHECKING
from urllib.parse import unquote

import jsonschema
import referencing
from referencing.exceptions import Unresolvable

from invariant_clarification_experiments.task._serialization import fail, load_json

if TYPE_CHECKING:
    from jsonschema.protocols import Validator

DIALECT = 'https://json-schema.org/draft/2020-12/schema'

# Visit only keyword positions that can contain schemas, not JSON literals such
# as const/examples/default or user-controlled property names.
_SCHEMA_CONTAINERS = (
    'properties',
    'patternProperties',
    '$defs',
    'dependentSchemas',
    'allOf',
    'anyOf',
    'oneOf',
    'prefixItems',
)
_SINGLE_SCHEMAS = (
    'additionalProperties',
    'contains',
    'else',
    'if',
    'items',
    'not',
    'propertyNames',
    'then',
    'unevaluatedItems',
    'unevaluatedProperties',
    'contentSchema',
)
_UNSUPPORTED_KEYWORDS = frozenset(
    (
        '$anchor',
        '$dynamicAnchor',
        '$dynamicRef',
        '$id',
        '$recursiveAnchor',
        '$recursiveRef',
        '$vocabulary',
        'additionalItems',
        'definitions',
        'dependencies',
    )
)


type _Pointer = tuple[str, ...]
type _Schema = dict[str, object] | bool


def _schema_children(schema: dict[str, object]) -> Iterator[tuple[_Pointer, _Schema]]:
    for keyword in _SCHEMA_CONTAINERS:
        children = schema.get(keyword)
        if isinstance(children, dict):
            yield from (((keyword, name), child) for name, child in children.items())
        elif isinstance(children, list):
            yield from (
                ((keyword, str(index)), child) for index, child in enumerate(children)
            )
    for keyword in _SINGLE_SCHEMAS:
        child = schema.get(keyword)
        if isinstance(child, (dict, bool)):
            yield (keyword,), child


def _local_pointer(ref: object) -> _Pointer:
    if ref == '#':
        return ()
    if not isinstance(ref, str) or not ref.startswith('#/'):
        fail('schema reference must be an in-document JSON Pointer')
    try:
        pointer = unquote(ref[2:], errors='strict')
    except UnicodeError:
        fail('invalid schema reference')
    if re.search(r'~(?![01])', pointer):
        fail('invalid schema reference')
    return tuple(
        part.replace('~1', '/').replace('~0', '~') for part in pointer.split('/')
    )


def _walk_schemas(schema: _Schema) -> Iterator[tuple[_Pointer, _Schema]]:
    pending: list[tuple[_Pointer, _Schema]] = [((), schema)]
    while pending:
        position, current = pending.pop()
        yield position, current
        if isinstance(current, dict):
            if position and '$schema' in current:
                fail('embedded JSON Schema dialect is unsupported')
            for path, child in _schema_children(current):
                pending.append((position + path, child))


def _offline_references(schema: dict[str, object]) -> None:
    schema_positions: set[_Pointer] = set()
    references: set[_Pointer] = set()
    for position, current in _walk_schemas(schema):
        schema_positions.add(position)
        if isinstance(current, bool):
            continue
        if _UNSUPPORTED_KEYWORDS.intersection(current):
            fail('unsupported JSON Schema keyword')
        ref = current.get('$ref')
        if ref is not None:
            references.add(_local_pointer(ref))
    if not references <= schema_positions:
        fail('dangling JSON Schema reference')


def offline_schema(raw: bytes) -> Validator:
    """Compile an explicitly versioned schema using no retriever."""
    schema = load_json(raw)
    if not isinstance(schema, dict) or schema.get('$schema') != DIALECT:
        fail('expected a Draft 2020-12 JSON Schema object')
    try:
        jsonschema.Draft202012Validator.check_schema(schema)
    except (jsonschema.exceptions.SchemaError, RecursionError, OverflowError):
        fail('invalid Draft 2020-12 JSON Schema')
    _offline_references(schema)
    return jsonschema.Draft202012Validator(schema, registry=referencing.Registry())


def matches(validator: Validator, instance: object) -> bool:
    """Match without surfacing schema, instance, or unresolved-reference values."""
    try:
        return validator.is_valid(instance)
    except (Unresolvable, RecursionError, ArithmeticError):
        fail('cannot evaluate JSON Schema')
    except re.error:
        fail('invalid JSON Schema regular expression')
