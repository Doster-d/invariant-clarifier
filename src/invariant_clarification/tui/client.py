"""Expose the terminal's verification contract over MCP."""

from __future__ import annotations

from collections.abc import Awaitable, Mapping
from typing import Protocol, Self

from invariant_clarification.domain.enums import ClarificationAnswer
from invariant_clarification.service.models import (
    DemoPreparedCheckRequest,
    ReadinessResponse,
    StateResponse,
)
from invariant_clarification.tui._client_calls import (
    AsyncToolCaller,
    VerificationRejectedError,
    call_tool,
)


class FastMcpClientLike(Protocol):
    """Describe the surface needed from a connected FastMCP client."""

    def call_tool(
        self,
        name: str,
        arguments: dict[str, object],
        /,
    ) -> Awaitable[object]:
        """Send arguments to a named tool."""


class VerificationClient(Protocol):
    """Read and update the duplicate-removal session.

    Mutations require the latest ``session_revision``. After a
    ``RevisionConflictError``, reopen the same project and session with
    ``open_project`` and review the new state before trying again. Open the
    project or use the bound session after ``ProjectStateError``. Inspect storage
    or workspace state after other ``PersistenceConflictError`` cases, and
    reconcile the workspace after ``WorkspaceReconciliationError``.
    Correct the input after a ``VerificationRejectedError``.
    Unexpected storage and communication failures propagate separately.
    """

    async def open_project(
        self,
        project_id: str | None = None,
        session_id: str | None = None,
    ) -> StateResponse:
        """Open or restore the requested project and session."""

    async def apply_answer(
        self,
        answer: ClarificationAnswer | str,
        expected_revision: int,
        proposed_candidate: Mapping[str, object] | None = None,
    ) -> StateResponse:
        """Record an answer enum or wire spelling, with a candidate for proposals."""

    async def get_state(self) -> StateResponse:
        """Refresh and return the bound session.

        A failed binding check clears authorization without advancing the revision.
        Reopen the same session to revalidate authorization.
        """

    async def check_readiness(self) -> ReadinessResponse:
        """Report blockers to implementation authorization."""

    async def approve_rule(
        self,
        candidate_id: str,
        expected_revision: int,
        question_id: str,
    ) -> StateResponse:
        """Approve a candidate against a resolved question."""

    async def record_prepared_checks(
        self,
        checks: list[Mapping[str, object]],
        change_id: str,
        basis_id: str,
        expected_revision: int,
    ) -> StateResponse:
        """Submit demo evidence linked to a change and decision basis."""


class McpVerificationClient:  # noqa: WPS214
    """Validate structured MCP replies and expose application failures."""

    def __init__(
        self,
        invoke: AsyncToolCaller,
    ) -> None:
        """Use the supplied asynchronous invocation for all tool calls."""
        self._invoke = invoke

    @classmethod
    def from_fastmcp_client(
        cls,
        client: FastMcpClientLike,
    ) -> Self:
        """Borrow an already-connected client without owning its lifecycle."""
        return cls(client.call_tool)

    async def open_project(
        self,
        project_id: str | None = None,
        session_id: str | None = None,
    ) -> StateResponse:
        """Open or restore the requested session on the server."""
        arguments: dict[str, object] = {}
        if project_id is not None:
            arguments['project_id'] = project_id
        if session_id is not None:
            arguments['session_id'] = session_id
        return StateResponse.model_validate(
            await call_tool(self._invoke, 'open_project', arguments),
        )

    async def get_state(self) -> StateResponse:
        """Refresh state and withhold authorization if its binding no longer holds."""
        return StateResponse.model_validate(
            await call_tool(self._invoke, 'get_state', {}),
        )

    async def apply_answer(
        self,
        answer: ClarificationAnswer | str,
        expected_revision: int,
        proposed_candidate: Mapping[str, object] | None = None,
    ) -> StateResponse:
        """Send a proposal payload only when supplied."""
        arguments: dict[str, object] = {
            'answer': answer.value
            if isinstance(answer, ClarificationAnswer)
            else answer,
            'expected_revision': expected_revision,
        }
        if proposed_candidate is not None:
            arguments['proposed_candidate'] = proposed_candidate
        return StateResponse.model_validate(
            await call_tool(self._invoke, 'apply_answer', arguments),
        )

    async def approve_rule(
        self,
        candidate_id: str,
        expected_revision: int,
        question_id: str,
    ) -> StateResponse:
        """Supply the terminal's approval scope, source, and basis."""
        return StateResponse.model_validate(
            await call_tool(
                self._invoke,
                'approve_rule',
                {
                    'candidate_id': candidate_id,
                    'expected_revision': expected_revision,
                    'scope': 'one list operation',
                    'source': 'user',
                    'basis': 'Textual approval',
                    'question_id': question_id,
                },
            ),
        )

    async def record_prepared_checks(
        self,
        checks: list[Mapping[str, object]],
        change_id: str,
        basis_id: str,
        expected_revision: int,
    ) -> StateResponse:
        """Validate demo evidence locally before sending it to the server."""
        try:
            for check in checks:
                DemoPreparedCheckRequest.parse_entry(check)
        except TypeError as error:
            raise VerificationRejectedError(str(error)) from error
        return StateResponse.model_validate(
            await call_tool(
                self._invoke,
                'record_prepared_checks',
                {
                    'checks': checks,
                    'change_id': change_id,
                    'basis_id': basis_id,
                    'expected_revision': expected_revision,
                },
            ),
        )

    async def check_readiness(self) -> ReadinessResponse:
        """Read the server's authorization readiness diagnostics."""
        return ReadinessResponse.model_validate(
            await call_tool(self._invoke, 'check_readiness', {}),
        )
