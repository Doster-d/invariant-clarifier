"""Read and validate metadata only through the declared manifest."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import BaseModel, ValidationError

from invariant_clarification_experiments.task._serialization import (
    MetadataError,
    fail,
    load_json,
    load_yaml,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

type Reader = Callable[[str], bytes]


def typed[Model: BaseModel](model: type[Model], document: object) -> Model:
    """Validate one closed model without exposing contents in diagnostics."""
    try:
        return model.model_validate(document)
    except ValidationError:
        reason = f'invalid {model.__name__} metadata'
        raise MetadataError(reason) from None


class Manifest:
    """Limit every referenced read to a canonical manifest member."""

    def __init__(self, hashes: Mapping[str, str], read: Reader) -> None:
        self.hashes = hashes
        self._read = read

    def require(self, path: str, *, under: str = '') -> None:
        """Require a reference in the manifest and, optionally, a subtree."""
        if not path.startswith(under) or path not in self.hashes:
            fail('metadata reference outside its permitted manifest paths')

    def read(self, path: str) -> bytes:
        """Read a manifest member through the configured bundle reader."""
        self.require(path)
        return self._read(path)

    def read_json[Model: BaseModel](self, model: type[Model], path: str) -> Model:
        """Decode and validate a manifest-backed JSON document."""
        return typed(model, load_json(self.read(path)))

    def read_yaml[Model: BaseModel](self, model: type[Model], path: str) -> Model:
        """Decode and validate a manifest-backed YAML document."""
        return typed(model, load_yaml(self.read(path)))

    def require_nonblank(self, paths: Iterable[str], reason: str) -> None:
        """Require retained content without interpreting it as proof."""
        for path in paths:
            if not self.read(path).strip():
                fail(reason)


def unique_index[Entry](
    entries: Iterable[Entry],
    key: Callable[[Entry], str],
    kind: str,
) -> dict[str, Entry]:
    """Index identifiers without allowing duplicates to replace earlier rows."""
    indexed: dict[str, Entry] = {}
    for entry in entries:
        identity = key(entry)
        if identity in indexed:
            fail(f'duplicate {kind} identifier')
        indexed[identity] = entry
    return indexed
