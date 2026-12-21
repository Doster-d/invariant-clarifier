"""Call verification operations and normalize their application failures."""

from collections.abc import Awaitable, Callable
from types import MappingProxyType

from fastmcp.exceptions import ToolError

from invariant_clarification.domain.errors import (
    PersistenceConflictError,
    ProjectStateError,
    RevisionConflictError,
    WorkspaceReconciliationError,
    fail,
)


class VerificationRejectedError(ValueError):
    """The operation was rejected; correct the request before trying again."""


type AsyncToolCaller = Callable[[str, dict[str, object]], Awaitable[object]]

_MCP_FAILURES = MappingProxyType(
    {
        'operation_rejected': VerificationRejectedError,
        'persistence_conflict': PersistenceConflictError,
        'project_precondition': ProjectStateError,
        'revision_conflict': RevisionConflictError,
        'workspace_reconciliation': WorkspaceReconciliationError,
    },
)


def _coded_mcp_failure(message: str) -> Exception | None:
    """Decode only recognized application tool errors."""
    code, _, detail = message.partition(': ')
    error_type = _MCP_FAILURES.get(code)
    return None if error_type is None else error_type(detail)


async def call_tool(
    invoke: AsyncToolCaller,
    name: str,
    arguments: dict[str, object],
) -> object:
    """Run an MCP invocation and decode its structured response."""
    try:
        tool_result = await invoke(name, arguments)
    except ToolError as error:
        translated = _coded_mcp_failure(str(error))
        if translated is not None:
            raise translated from error
        raise
    return _result_data(name, tool_result)


def _result_failure(name: str, blocks: object) -> Exception:
    block = blocks[0] if isinstance(blocks, list) and blocks else None
    text = getattr(block, 'text', None)
    if isinstance(text, str):
        error = _coded_mcp_failure(text)
        if error is not None:
            return error
    return RuntimeError(f'MCP tool {name} failed: {blocks}')


def _result_data(name: str, tool_result: object) -> object:
    if getattr(tool_result, 'is_error', False):
        blocks = getattr(tool_result, 'content', 'unknown MCP error')
        raise _result_failure(name, blocks)
    structured = getattr(tool_result, 'structured_content', None)
    if structured is not None:
        return structured
    tool_data = getattr(tool_result, 'data', None)
    if tool_data is not None:
        return tool_data
    return fail(ValueError, f'MCP tool {name} returned no structured data')
