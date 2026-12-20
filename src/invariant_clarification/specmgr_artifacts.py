"""Apply an approved exact QA or DEC body edit through a private SpecMgr process."""

from dataclasses import dataclass
from pathlib import Path

from invariant_clarification._specmgr_document import (
    DocumentRevision,
    artifact_path,
    canonical_path,
    read_artifact,
)
from invariant_clarification._specmgr_native import NativeArtifact, native_client
from invariant_clarification._specmgr_types import (
    AuthorizedSpecMgrTarget,
    Refusal,
    SpecMgrArtifactError,
    SpecMgrEditResult,
)

_DEFAULT_DOCS_ROOT = Path('docs')
_SHARD_DEPTH = 2


def _check_native_scan(domain: Path) -> None:
    for directory, subdirs, files in domain.walk():
        if any((directory / name).is_symlink() for name in files):
            raise SpecMgrArtifactError(Refusal.LINK)
        if len(directory.relative_to(domain).parts) == _SHARD_DEPTH:
            subdirs.clear()


@dataclass(frozen=True, slots=True)
class _WorkspaceArtifact:
    root: Path
    docs: Path
    path: Path

    @classmethod
    def select(
        cls, workspace: Path, docs_root: Path, target: AuthorizedSpecMgrTarget
    ) -> '_WorkspaceArtifact':
        root = canonical_path(workspace.absolute())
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
        baseline = DocumentRevision.load(self.path, target)
        before, after = baseline.prepare(*replacement)
        _check_native_scan(self.docs / target.kind)
        async with native_client(executable, self.root, self.docs) as client:
            native = NativeArtifact(
                client, target.document_id, target.kind, self.path.parent.parent.name
            )
            await native.verify_path(self.path)
            await _apply_native(native, self.path, baseline, before, replacement)
            await native.verify_body(after)
        return baseline.verified_result(self.path, after)


async def _apply_native(
    native: NativeArtifact,
    path: Path,
    baseline: DocumentRevision,
    before: str,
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
    await native.verify_body(before)
    if read_artifact(path) != baseline.file_bytes:
        raise SpecMgrArtifactError(Refusal.STALE)
    updated = await native.edit(*replacement)
    expected = {**metadata, 'updated': updated['updated']}
    if updated != expected or await native.frontmatter() != updated:
        raise SpecMgrArtifactError(Refusal.NATIVE_HEADER)


async def apply_specmgr_edit(
    workspace: Path,
    target: AuthorizedSpecMgrTarget,
    *,
    executable: Path,
    replacement: tuple[str, str],
    docs_root: Path = _DEFAULT_DOCS_ROOT,
) -> SpecMgrEditResult:
    """Edit one approved file in a trusted, audited, exclusive disposable workspace.

    The operator must supply the absolute path of a trusted SpecMgr installation.
    Pass the exact old and new body text, respectively, in ``replacement``.
    SpecMgr may reserialize the supported frontmatter and update its timestamp.
    There is no OS sandbox or rollback: discard the workspace if a failure occurs
    after the native write. Relative docs and artifact paths start at the workspace.
    """
    target.validate()
    try:
        return await _WorkspaceArtifact.select(workspace, docs_root, target).apply(
            executable, target, replacement
        )
    except (OSError, UnicodeError, RuntimeError) as exc:
        raise SpecMgrArtifactError(Refusal.PROCESS) from exc
