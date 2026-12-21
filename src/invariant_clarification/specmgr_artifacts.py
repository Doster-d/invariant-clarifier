"""Apply an approved exact QA or DEC body edit through a private SpecMgr process."""

from pathlib import Path

from invariant_clarification.integrations.specmgr._edit import WorkspaceArtifact
from invariant_clarification.integrations.specmgr._types import (
    AuthorizedSpecMgrTarget,
    Refusal,
    SpecMgrArtifactError,
    SpecMgrEditResult,
)

_DEFAULT_DOCS_ROOT = Path('docs')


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
        return await WorkspaceArtifact.select(workspace, docs_root, target).apply(
            executable, target, replacement
        )
    except (OSError, UnicodeError, RuntimeError):
        raise SpecMgrArtifactError(Refusal.PROCESS) from None
