"""Apply and verify an exact edit in SpecMgr's native document layout."""

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from invariant_clarification.integrations.specmgr._document import (
    DocumentRevision,
    artifact_path,
    read_artifact,
    require_canonical_path,
)
from invariant_clarification.integrations.specmgr._native import (
    NativeArtifact,
    native_client,
)
from invariant_clarification.integrations.specmgr._types import (
    AuthorizedSpecMgrTarget,
    Refusal,
    SpecMgrArtifactError,
    SpecMgrEditResult,
)

_SHARD_DEPTH = 2


def _check_native_scan(domain: Path) -> None:
    for directory, subdirs, files in domain.walk():
        if any((directory / name).is_symlink() for name in files):
            raise SpecMgrArtifactError(Refusal.LINK)
        if len(directory.relative_to(domain).parts) == _SHARD_DEPTH:
            subdirs.clear()


@dataclass(frozen=True, slots=True)
class WorkspaceArtifact:
    """The approved artifact selected in a SpecMgr workspace."""

    root: Path
    docs: Path
    path: Path

    @classmethod
    def select(
        cls, workspace: Path, docs_root: Path, target: AuthorizedSpecMgrTarget
    ) -> 'WorkspaceArtifact':
        """Validate that the approved path is inside the native workspace tree."""
        root = require_canonical_path(workspace.absolute())
        docs = root / docs_root
        if not docs.is_relative_to(root):
            raise SpecMgrArtifactError(Refusal.OUTSIDE)
        path = artifact_path(docs, root / target.path, target.kind)
        return cls(root, docs, path)

    async def apply(
        self,
        executable: Path,
        target: AuthorizedSpecMgrTarget,
        replacement: tuple[str, str],
    ) -> SpecMgrEditResult:
        """Check the approved baseline and verify the edit through MCP and on disk."""
        baseline = DocumentRevision.load(self.path, target)
        before, after = baseline.prepare(*replacement)
        _check_native_scan(self.docs / target.kind)
        async with native_client(executable, self.root, self.docs) as client:
            native = NativeArtifact(
                client, target.document_id, target.kind, self.path.parent.parent.name
            )
            await native.verify_path(self.path)
            await _apply_native(
                native, self.path, baseline, (before, after), replacement
            )
        with _post_edit_verification():
            return baseline.verified_result(self.path, after)


@contextmanager
def _post_edit_verification() -> Generator[None]:
    try:
        yield
    except SpecMgrArtifactError as exc:
        message = f'SpecMgr post-edit verification failed; discard the workspace. {exc}'
        raise SpecMgrArtifactError(message) from None
    except (OSError, UnicodeError, RuntimeError):
        raise SpecMgrArtifactError(Refusal.POST_EDIT) from None


async def _apply_native(
    native: NativeArtifact,
    path: Path,
    baseline: DocumentRevision,
    bodies: tuple[str, str],
    replacement: tuple[str, str],
) -> None:
    metadata = await native.frontmatter()
    native_identity = (
        metadata.get('type'),
        metadata.get('id'),
        metadata.get('version'),
    )
    if native_identity != (native.kind, native.document_id, baseline.revision):
        raise SpecMgrArtifactError(Refusal.IDENTITY)
    await native.verify_body(bodies[0])
    if read_artifact(path) != baseline.file_bytes:
        raise SpecMgrArtifactError(Refusal.STALE)
    updated = await native.edit(*replacement)
    with _post_edit_verification():
        expected = {**metadata, 'updated': updated['updated']}
        if updated != expected or await native.frontmatter() != updated:
            raise SpecMgrArtifactError(Refusal.NATIVE_HEADER)
        await native.verify_body(bodies[1])
