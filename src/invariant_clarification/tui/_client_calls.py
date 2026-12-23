"""Call verification operations and normalize their application failures."""

from collections.abc import Awaitable, Callable
from types import MappingProxyType
from typing import Self

from fastmcp.exceptions import ToolError
from jsonschema.exceptions import ValidationError as SchemaValidationError
from pydantic import BaseModel, ValidationError

from invariant_clarification.domain.errors import (
    PersistenceConflictError,
    ProjectStateError,
    RevisionConflictError,
    WorkspaceReconciliationError,
    fail,
)


class VerificationResponseError(ValueError):
    """A successful remote reply did not contain a valid response."""

    @classmethod
    def from_sdk(cls, name: str, error: RuntimeError) -> Self | None:
        """Recognize the two malformed-result errors from MCP's client session."""
        # MCP 2.4 uses RuntimeError for unrelated schema and authorization failures
        # as well, so match only the reply-specific messages and cause shapes.
        detail = str(error)
        if error.__cause__ is None:
            missing = (
                f'Tool {name} has an output schema '
                'but did not return structured content'
            )
            if detail == missing:
                return cls(f'MCP tool {name} returned no structured data')
        elif isinstance(error.__cause__, SchemaValidationError) and detail.startswith(
            f'Invalid structured content returned by tool {name}: '
        ):
            return cls(f'MCP tool {name} returned invalid structured data')
        return None


class VerificationRejectedError(ValueError):
    """The operation was rejected; correct the request before trying again."""


class VerificationToolError(RuntimeError):
    """The MCP server returned an uncoded tool failure."""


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


async def call_tool[ResponseT: BaseModel](
    invoke: AsyncToolCaller,
    name: str,
    arguments: dict[str, object],
    response_model: type[ResponseT],
) -> ResponseT:
    """Run an MCP invocation and validate its structured response."""
    try:
        tool_result = await invoke(name, arguments)
    except (ToolError, RuntimeError) as error:
        translated = (
            _coded_mcp_failure(str(error))
            if isinstance(error, ToolError)
            else VerificationResponseError.from_sdk(name, error)
        )
        if translated is not None:
            raise translated from error
        raise
    response = _result_data(name, tool_result)
    try:
        return response_model.model_validate(response)
    except ValidationError as error:
        message = f'MCP tool {name} returned invalid structured data'
        raise VerificationResponseError(message) from error


def _result_failure(name: str, blocks: object) -> Exception:
    block = blocks[0] if isinstance(blocks, list) and blocks else None
    text = getattr(block, 'text', None)
    if isinstance(text, str):
        error = _coded_mcp_failure(text)
        if error is not None:
            return error
    return VerificationToolError(f'MCP tool {name} failed: {blocks}')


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
    return fail(
        VerificationResponseError, f'MCP tool {name} returned no structured data'
    )
