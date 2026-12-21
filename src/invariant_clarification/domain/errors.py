"""Shared error types and helpers for validated domain boundaries."""

from typing import NoReturn

from invariant_clarification.domain import _persistence_errors

PersistenceConflictError = _persistence_errors.PersistenceConflictError
RevisionConflictError = _persistence_errors.RevisionConflictError
StoredStateError = _persistence_errors.StoredStateError
WorkspaceReconciliationError = _persistence_errors.WorkspaceReconciliationError


class InvalidObservationError(ValueError):
    """Raised when a value is not JSON-compatible."""


class CandidateConflictError(RuntimeError):
    """Raised when a clarification answer excludes every candidate."""


class ProjectStateError(PersistenceConflictError):
    """The operation requires an open project with the requested binding."""


def fail(error_type: type[Exception], message: str) -> NoReturn:
    """Raise a typed validation error with a stable message."""
    raise error_type(message)
