"""State-owning local application service and MCP boundary."""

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

__all__ = (  # noqa: WPS410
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


def __getattr__(name: str) -> object:  # noqa: WPS413 - lazy public exports
    """Load server and storage exports only when requested."""
    if name == 'LocalVerificationService':
        return getattr(import_module('invariant_clarification.service.api'), name)
    if name in {
        'ArtifactRecord',
        'ArtifactRepository',
        'SQLiteArtifactRepository',
        'WorkspaceArtifactRepository',
    }:
        return getattr(import_module('invariant_clarification.service.artifacts'), name)
    if name in {'create_mcp_server', 'run_mcp_server'}:
        return getattr(import_module('invariant_clarification.service.transport'), name)
    message = f'module {__name__!r} has no attribute {name!r}'
    raise AttributeError(message)
