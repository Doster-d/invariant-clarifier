"""Shared error types and helpers for validated domain boundaries."""

from typing import NoReturn


class InvalidObservationError(ValueError):
    """Raised when a value is not JSON-compatible."""


class CandidateConflictError(RuntimeError):
    """Raised when a clarification answer excludes every candidate."""


class PersistenceConflictError(RuntimeError):
    """Raised when a revision already stores different session state."""


def fail(error_type: type[Exception], message: str) -> NoReturn:
    """Raise a typed validation error with a stable message."""
    raise error_type(message)
