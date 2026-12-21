"""Typed read-only projection of an aggregate-owned field."""

from collections.abc import Callable
from typing import Never, Self, overload

from invariant_clarification.domain.errors import fail


class ReadOnly[Owner, Field]:
    """Expose a typed field without allowing callers to assign it."""

    def __init__(self, getter: Callable[[Owner], Field]) -> None:
        """Bind the projection used for instance reads."""
        self._getter = getter

    @overload
    def __get__(self, instance: None, _owner: type[Owner]) -> Self: ...

    @overload
    def __get__(self, instance: Owner, _owner: type[Owner] | None = None) -> Field: ...

    def __get__(
        self,
        instance: Owner | None,
        _owner: type[Owner] | None = None,
    ) -> Self | Field:
        """Return the projected field when accessed from an instance."""
        return self if instance is None else self._getter(instance)

    def __set__(self, instance: Owner, _assigned: Never) -> Never:
        """Leave state updates to the aggregate transitions."""
        return fail(AttributeError, 'read-only session field')
