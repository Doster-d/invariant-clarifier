"""Keep database diagnostics out of readiness and external error messages."""

from collections.abc import Generator
from contextlib import contextmanager

from sqlalchemy.exc import SQLAlchemyError

from invariant_clarification.domain.errors import StoredStateError


class StorageOperationError(RuntimeError):
    """Signal a storage failure without exposing backend details."""


@contextmanager
def redact_storage_errors() -> Generator[None]:
    """Give failed state reads a stable classification across clients."""
    try:
        yield
    except (SQLAlchemyError, StoredStateError):
        raise StorageOperationError from None
