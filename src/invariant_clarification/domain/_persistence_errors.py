"""Typed errors for stored snapshots and durable workspace writes."""


class PersistenceConflictError(RuntimeError):
    """Raised when a revision already stores different session state."""


class RevisionConflictError(PersistenceConflictError):
    """A newer session revision invalidated the client's request."""


class StoredStateError(RuntimeError):
    """Stored state could not be decoded or does not match its durable identity."""


class WorkspaceReconciliationError(PersistenceConflictError):
    """A pending workspace write cannot be safely resumed automatically."""
