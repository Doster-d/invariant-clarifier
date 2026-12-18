"""Client seams used by the Textual application."""

from collections.abc import Awaitable, Callable, Mapping
from typing import Any, Protocol, Self, cast

from invariant_clarification.service import LocalVerificationService
from invariant_clarification.service.models import ReadinessResponse, StateResponse


class AsyncToolCaller(Protocol):
    """Call one MCP tool asynchronously."""

    def __call__(
        self,
        name: str,
        arguments: Mapping[str, Any],
    ) -> Awaitable[object]:
        """Return one asynchronous MCP result."""


class FastMcpClientLike(Protocol):
    """Expose the call method used by a FastMCP client."""

    @property
    def call_tool(self) -> object:
        """Return the asynchronous MCP tool caller."""
        ...


async def _call_tool(
    invoke: Callable[[str, Mapping[str, Any]], Awaitable[object]],
    name: str,
    arguments: Mapping[str, Any],
) -> object:
    tool_result = await invoke(name, arguments)
    if getattr(tool_result, 'is_error', False):
        error_content = getattr(tool_result, 'content', 'unknown MCP error')
        raise RuntimeError(  # noqa: TRY003
            f'MCP tool {name} failed: {error_content}',
        )
    structured_content = getattr(tool_result, 'structured_content', None)
    if structured_content is not None:
        return structured_content
    tool_data = getattr(tool_result, 'data', None)
    if tool_data is not None:
        return tool_data
    raise ValueError(  # noqa: TRY003
        f'MCP tool {name} returned no structured data',
    )


class VerificationClient(Protocol):
    """Provide application operations to the Textual client."""

    async def open_project(self) -> StateResponse:
        """Open the duplicate-removal project."""

    async def apply_answer(
        self,
        answer: str,
        expected_revision: int,
        proposed_candidate: Mapping[str, object] | None = None,
    ) -> StateResponse:
        """Apply one answer."""

    async def get_state(self) -> StateResponse:
        """Return the current state."""

    async def check_readiness(self) -> ReadinessResponse:
        """Return readiness diagnostics."""

    async def approve_rule(
        self,
        candidate_id: str,
        expected_revision: int,
        question_id: str,
    ) -> StateResponse:
        """Approve one candidate rule."""

    async def record_prepared_checks(
        self,
        checks: list[Mapping[str, object]],
        change_id: str,
        basis_id: str,
        expected_revision: int,
    ) -> StateResponse:
        """Record external prepared checks."""


class InProcessVerificationClient:
    """Call the local service directly without accessing its persistence."""

    def __init__(self, service: LocalVerificationService) -> None:
        """Create a client for a state-owning service."""
        self._service = service

    async def open_project(self) -> StateResponse:
        """Open the duplicate-removal project."""
        return self._service.open_project()

    async def get_state(self) -> StateResponse:
        """Return the current state through the service."""
        return self._service.get_state()

    async def check_readiness(self) -> ReadinessResponse:
        """Return readiness diagnostics through the service."""
        return self._service.check_readiness()

    async def apply_answer(
        self,
        answer: str,
        expected_revision: int,
        proposed_candidate: Mapping[str, object] | None = None,
    ) -> StateResponse:
        """Apply one answer through the service."""
        return self._service.apply_answer(
            answer,
            expected_revision,
            proposed_candidate=proposed_candidate,
        )

    async def approve_rule(
        self,
        candidate_id: str,
        expected_revision: int,
        question_id: str,
    ) -> StateResponse:
        """Approve one candidate through the service."""
        return self._service.approve_rule(
            candidate_id,
            expected_revision,
            scope='one list operation',
            source='user',
            basis='Textual approval',
            question_id=question_id,
        )

    async def record_prepared_checks(
        self,
        checks: list[Mapping[str, object]],
        change_id: str,
        basis_id: str,
        expected_revision: int,
    ) -> StateResponse:
        """Record external prepared checks through the service."""
        return self._service.record_prepared_checks(
            checks,
            change_id=change_id,
            basis_id=basis_id,
            expected_revision=expected_revision,
        )


class McpVerificationClient:  # noqa: WPS214
    """Adapt an asynchronous MCP invocation to the Textual client seam."""

    def __init__(
        self,
        invoke: Callable[[str, Mapping[str, Any]], Awaitable[object]],
    ) -> None:
        """Create a client around an asynchronous tool invoker."""
        self._invoke = invoke

    @classmethod
    def from_fastmcp_client(
        cls,
        client: FastMcpClientLike,
    ) -> Self:
        """Adapt a connected ``fastmcp.Client`` instance."""
        return cls(cast(AsyncToolCaller, client.call_tool))

    async def open_project(self) -> StateResponse:
        """Open the duplicate-removal project over MCP."""
        return StateResponse.model_validate(
            await _call_tool(self._invoke, 'open_project', {}),
        )

    async def get_state(self) -> StateResponse:
        """Return the current state over MCP."""
        return StateResponse.model_validate(
            await _call_tool(self._invoke, 'get_state', {}),
        )

    async def apply_answer(
        self,
        answer: str,
        expected_revision: int,
        proposed_candidate: Mapping[str, object] | None = None,
    ) -> StateResponse:
        """Apply one answer over MCP."""
        arguments: dict[str, object] = {
            'answer': answer,
            'expected_revision': expected_revision,
        }
        if proposed_candidate is not None:
            arguments['proposed_candidate'] = proposed_candidate
        return StateResponse.model_validate(
            await _call_tool(self._invoke, 'apply_answer', arguments),
        )

    async def approve_rule(
        self,
        candidate_id: str,
        expected_revision: int,
        question_id: str,
    ) -> StateResponse:
        """Approve one candidate over MCP."""
        return StateResponse.model_validate(
            await _call_tool(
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
        """Record external prepared checks over MCP."""
        return StateResponse.model_validate(
            await _call_tool(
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
        """Read readiness over MCP."""
        return ReadinessResponse.model_validate(
            await _call_tool(self._invoke, 'check_readiness', {}),
        )
