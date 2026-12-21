"""State-owning local application service and MCP boundary."""
# flake8: noqa: WPS410, WPS412

from importlib import import_module
from typing import TYPE_CHECKING

from invariant_clarification.service.models import (
    ReadinessResponse,
    StateResponse,
)

if TYPE_CHECKING:
    from invariant_clarification.service.api import LocalVerificationService
    from invariant_clarification.service.artifacts import (
        ArtifactRecord,
        ArtifactRepository,
        SQLiteArtifactRepository,
        WorkspaceArtifactRepository,
    )
    from invariant_clarification.service.transport import (
        create_mcp_server,
        run_mcp_server,
    )

_IMPLEMENTATION_MODULES = {
    'ArtifactRecord': '.artifacts',
    'ArtifactRepository': '.artifacts',
    'LocalVerificationService': '.api',
    'SQLiteArtifactRepository': '.artifacts',
    'WorkspaceArtifactRepository': '.artifacts',
    'create_mcp_server': '.transport',
    'run_mcp_server': '.transport',
}

__all__ = (
    'ArtifactRecord',
    'ArtifactRepository',
    'LocalVerificationService',
    'ReadinessResponse',
    'SQLiteArtifactRepository',
    'StateResponse',
    'WorkspaceArtifactRepository',
    'create_mcp_server',
    'run_mcp_server',
)


def __getattr__(name: str) -> object:
    """Load server and storage exports only when requested."""
    module = _IMPLEMENTATION_MODULES.get(name)
    if module is not None:
        return getattr(import_module(module, __name__), name)
    message = f'module {__name__!r} has no attribute {name!r}'
    raise AttributeError(message)
