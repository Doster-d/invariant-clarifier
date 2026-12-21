"""Expose a single local verification service over MCP."""

from collections.abc import Generator
from contextlib import contextmanager
from ipaddress import ip_address
from pathlib import Path

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import StrictInt
from reqstool_python_decorators.decorators.decorators import Requirements

from invariant_clarification.domain.errors import (
    CandidateConflictError,
    PersistenceConflictError,
    ProjectStateError,
    RevisionConflictError,
    WorkspaceReconciliationError,
)
from invariant_clarification.service import _attribution, _storage_errors
from invariant_clarification.service.api import LocalVerificationService
from invariant_clarification.service.models import (
    DemoPreparedCheckRequest,
    StateResponse,
)

_LOOPBACK_HOST = '127.0.0.1'


class _StorageToolError(ToolError):
    def __init__(self) -> None:
        super().__init__('State database operation failed.')


@contextmanager
def _translate_tool_errors() -> Generator[None]:
    try:
        with _storage_errors.redact_storage_errors(), _attribution.unverified_mcp():
            yield
    except _storage_errors.StorageOperationError:
        raise _StorageToolError from None
    except PersistenceConflictError as conflict:
        raise ToolError(_conflict_message(conflict)) from None
    except (CandidateConflictError, ValueError, TypeError):
        rejected = 'operation_rejected: The requested operation is not valid.'
        raise ToolError(rejected) from None


def _conflict_message(conflict: PersistenceConflictError) -> str:
    if isinstance(conflict, ProjectStateError):
        return (
            'project_precondition: Open the project or use a separate service '
            'for a different project or session.'
        )
    if isinstance(conflict, RevisionConflictError):
        return 'revision_conflict: Project or session state has changed.'
    if isinstance(conflict, WorkspaceReconciliationError):
        return 'workspace_reconciliation: Inspect the pending write and Git history.'
    return 'persistence_conflict: The current state conflicts with stored state.'


class _McpMutations:
    def __init__(self, service: LocalVerificationService) -> None:
        self._service = service

    def record_prepared_checks(
        self,
        checks: list[DemoPreparedCheckRequest],
        change_id: str,
        basis_id: str,
        expected_revision: StrictInt,
    ) -> StateResponse:
        """Record demo check evidence and return updated state.

        The service grants implementation authorization only after it verifies
        preparation, rule approval, and technical readiness. Inspect authorization
        and readiness.
        """
        return self._service.record_prepared_checks(
            checks,
            change_id=change_id,
            basis_id=basis_id,
            expected_revision=expected_revision,
        )


@Requirements(
    'invariant-clarification:CORE_APP_0004',
    'invariant-clarification:CORE_APP_0004.2',
)
def create_mcp_server(service: LocalVerificationService) -> FastMCP:
    """Expose the service's single bound project and session to MCP clients."""
    mcp = FastMCP('Invariant Clarifier', mask_error_details=True)
    mutations = _McpMutations(service)
    translate_errors = _translate_tool_errors()
    mcp.tool(translate_errors(service.open_project))
    mcp.tool(translate_errors(service.get_state))
    mcp.tool(translate_errors(service.apply_answer))
    mcp.tool(translate_errors(service.approve_rule))
    mcp.tool(translate_errors(mutations.record_prepared_checks))
    mcp.tool(translate_errors(service.check_readiness))
    return mcp


def run_mcp_server(
    host: str = _LOOPBACK_HOST,
    port: int = 8000,
    database_path: str | Path = 'invariant.sqlite3',
    project_root: str | Path | None = None,
) -> None:
    """Run the application MCP server over loopback Streamable HTTP."""
    bind_host = _loopback_host(host)
    server = create_mcp_server(
        LocalVerificationService(
            database_path,
            project_root=project_root,
        ),
    )
    server.run(transport='streamable-http', host=bind_host, port=port)


def _loopback_host(host: str) -> str:
    message = 'MCP server host must be a loopback address or localhost.'
    try:
        address = ip_address(_LOOPBACK_HOST if host.lower() == 'localhost' else host)
    except ValueError:
        raise ValueError(message) from None
    if not address.is_loopback:
        raise ValueError(message)
    return str(address)
