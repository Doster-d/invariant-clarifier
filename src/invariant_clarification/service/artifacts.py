"""Public artifact repository contracts for verification service clients."""

from invariant_clarification.persistence._artifact_records import (
    ArtifactRecord,
    ArtifactRevision,
    RevisionWrite,
)
from invariant_clarification.persistence._artifact_store import SQLiteArtifactRepository
from invariant_clarification.persistence.artifacts import (
    ArtifactRepository,
    TransactionalArtifactRepository,
    WorkspaceArtifactRepository,
)
from invariant_clarification.persistence.workspace._native_artifacts import (
    NativeArtifactEdit,
    native_file_metadata,
)
from invariant_clarification.persistence.workspace._publication import (
    WorkspaceWriteRejectedError,
)

__all__ = (  # noqa: WPS410 - declare the stable repository interface
    'ArtifactRecord',
    'ArtifactRepository',
    'ArtifactRevision',
    'NativeArtifactEdit',
    'RevisionWrite',
    'SQLiteArtifactRepository',
    'TransactionalArtifactRepository',
    'WorkspaceArtifactRepository',
    'WorkspaceWriteRejectedError',
    'native_file_metadata',
)
