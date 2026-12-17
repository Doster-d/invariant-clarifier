"""Immutable JSON container implementations."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import ClassVar, NoReturn, overload

from invariant_clarification.domain.errors import fail
from invariant_clarification.domain.types import JsonValue


@dataclass(frozen=True, slots=True, eq=False)
class FrozenList(Sequence[JsonValue]):
    """An immutable sequence that preserves JSON list semantics."""

    _items: tuple[JsonValue, ...]  # noqa: WPS110

    __hash__: ClassVar[None] = None

    @overload
    def __getitem__(self, index: int) -> JsonValue: ...

    @overload
    def __getitem__(self, index: slice) -> tuple[JsonValue, ...]: ...

    def __getitem__(
        self,
        index: int | slice,
    ) -> JsonValue | tuple[JsonValue, ...]:
        """Return one value or an immutable slice."""
        return self._items[index]

    def __len__(self) -> int:
        """Return the number of stored values."""
        return len(self._items)

    def __eq__(self, other: object) -> bool:
        """Compare values with other sequences."""
        if not isinstance(other, Sequence) or isinstance(other, (str, bytes)):
            return False
        return tuple(self) == tuple(other)

    def append(self, _member: JsonValue) -> NoReturn:
        """Reject list-style mutation."""
        return fail(TypeError, 'immutable JSON value')

    def __setitem__(self, _index: object, _member: object) -> NoReturn:
        """Reject item assignment."""
        return fail(TypeError, 'immutable JSON value')


@dataclass(frozen=True, slots=True, eq=False)
class FrozenDict(Mapping[str, JsonValue]):
    """An immutable mapping that preserves JSON object semantics."""

    _items: Mapping[str, JsonValue]  # noqa: WPS110

    __hash__: ClassVar[None] = None

    def __getitem__(self, key: str) -> JsonValue:
        """Return one value by key."""
        return self._items[key]

    def __iter__(self) -> Iterator[str]:
        """Iterate over stored keys."""
        return iter(self._items)

    def __len__(self) -> int:
        """Return the number of stored keys."""
        return len(self._items)

    def __eq__(self, other: object) -> bool:
        """Compare values with other mappings."""
        if not isinstance(other, Mapping):
            return False
        return dict(self.items()) == dict(other.items())

    def __setitem__(self, _key: object, _member: object) -> NoReturn:
        """Reject item assignment."""
        return fail(TypeError, 'immutable JSON value')


def mutable_json(candidate: JsonValue) -> JsonValue:
    """Return a recursively mutable copy for serializers and CEL."""
    if isinstance(candidate, FrozenDict):
        return {key: mutable_json(member) for key, member in candidate.items()}
    if isinstance(candidate, FrozenList):
        return [mutable_json(member) for member in candidate]
    if isinstance(candidate, Mapping):
        return {key: mutable_json(member) for key, member in candidate.items()}
    if isinstance(candidate, Sequence) and not isinstance(candidate, (str, bytes)):
        return [mutable_json(member) for member in candidate]
    return candidate


def frozen_mapping(entries: Mapping[str, JsonValue]) -> FrozenDict:
    """Create an immutable mapping from a defensive copy."""
    return FrozenDict(MappingProxyType(dict(entries)))


def frozen_sequence(entries: Iterable[JsonValue]) -> FrozenList:
    """Create an immutable sequence from a defensive copy."""
    return FrozenList(tuple(entries))
