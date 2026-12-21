"""One durable intent and its journal-owned publication phases."""

from collections.abc import Callable
from dataclasses import dataclass, field

from invariant_clarification.domain.errors import PersistenceConflictError, fail
from invariant_clarification.persistence.schema import WorkspaceWriteIntent


class WorkspaceWriteRejectedError(PersistenceConflictError):
    """This attempt claimed the operation and left no managed workspace write."""


@dataclass(slots=True)
class WorkspacePublication:
    """Claim and bind the same pending workspace write."""

    intent: WorkspaceWriteIntent
    claim: Callable[[], None] | None
    bind: Callable[[str], None]
    needs_reconciliation: bool = field(init=False)

    def __post_init__(self) -> None:
        """Resume the journal phase without claiming a previously started write."""
        self.needs_reconciliation = (
            self.intent.publication_started is True and self.intent.bound_commit is None
        )

    def start(self) -> None:
        """Track the claim only after this caller wins it in SQLite."""
        if self.claim is None:
            fail(PersistenceConflictError, 'workspace publication requires a claim')
        self.claim()
        self.needs_reconciliation = True

    @property
    def reflog_action(self) -> str | None:
        """Identify the Git commit attempt for an unambiguous exact retry."""
        operation = self.intent.operation_id
        return None if operation is None else f'invariant-write:{operation}'

    def assert_base(self, head: str) -> None:
        """Permit a new write only at the unclaimed, unbound base."""
        if self.intent.base_commit != head or self.intent.bound_commit is not None:
            fail(PersistenceConflictError, 'workspace HEAD differs from pending base')
        # A started operation may have published even if HEAD and its reflog were reset.
        if self.intent.publication_started is not False or self.claim is None:
            fail(PersistenceConflictError, 'pending workspace publication is uncertain')

    def bind_verified(
        self,
        commit_id: str,
        parent: str,
        witnesses: Callable[[str], list[str]],
    ) -> None:
        """Accept only the verified commit bound by the journal or its Git witness."""
        bound = self.intent.bound_commit
        if parent != self.intent.base_commit or (
            bound is not None and bound != commit_id
        ):
            fail(
                PersistenceConflictError, 'workspace commit differs from pending intent'
            )
        if bound is None:
            self._assert_witness(commit_id, witnesses)
            self.bind(commit_id)
            self.needs_reconciliation = False

    def _assert_witness(
        self,
        commit_id: str,
        witnesses: Callable[[str], list[str]],
    ) -> None:
        action = self.reflog_action
        if action is None or witnesses(action) != [commit_id]:
            fail(
                PersistenceConflictError,
                'workspace Git reflog does not prove the pending commit',
            )
