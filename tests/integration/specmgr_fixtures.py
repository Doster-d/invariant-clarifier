"""Build approved native SpecMgr documents for integration tests."""

import asyncio
from hashlib import sha256
from pathlib import Path

from invariant_clarification.specmgr_artifacts import (
    AuthorizedSpecMgrTarget,
    SpecMgrEditResult,
    apply_specmgr_edit,
)

DOC_ID = '2026a002-0000-4000-8000-000000000002'
OLD_TEXT = 'Keep exactly one copy.'
NEW_TEXT = 'Keep the first copy only.'
DEC = 'dec'
REVISION = '1.0.0'
UNUSED_EXECUTABLE = Path('/usr/bin/specmgr')
DOCS_ROOT = Path('native/specifications')
DEC_BODY = """\
# Preserve one copy

## Context and Problem Statement

Duplicate values can be removed entirely or reduced to one copy.

## Decision Drivers

Preserve unique values.

## Considered Options

Keep one copy or remove every occurrence.

## Decision Outcome

Keep exactly one copy.

### Consequences

Ordering still matters.

### Confirmation

Execute the registered test case.

## Roles and Responsibilities

### Accountable

The synthetic fixture owner.

### Responsible

- The acceptance runner.

## Source

Synthetic acceptance fixture.
"""


def document(
    workspace: Path,
    kind: str = DEC,
    *,
    body: str = DEC_BODY,
    revision: str = REVISION,
) -> AuthorizedSpecMgrTarget:
    """Write a real native document and approve its exact bytes."""
    language_dir = workspace / DOCS_ROOT / kind / 'en'
    path = language_dir / '20' / f'{DOC_ID}-sample.md'
    path.parent.mkdir(parents=True, exist_ok=True)
    status = (
        'classification: null\nstatus: accepted' if kind == DEC else 'status: active'
    )
    version = f'version: {revision}\n' if revision else ''
    file_bytes = (
        '---\n'
        "created: '2026-01-01T00:00:00.000Z'\n"
        f'id: {DOC_ID}\n'
        f'{status}\n'
        f'type: {kind}\n'
        "updated: '2026-01-01T00:00:00.000Z'\n"
        f'{version}---\n\n{body}'
    ).encode()
    path.write_bytes(file_bytes)
    return AuthorizedSpecMgrTarget(
        kind=kind,
        path=path,
        document_id=DOC_ID,
        baseline_sha256=sha256(file_bytes).hexdigest(),
    )


def apply(
    workspace: Path,
    target: AuthorizedSpecMgrTarget,
    *,
    executable: Path = UNUSED_EXECUTABLE,
    old_text: str = OLD_TEXT,
    new_text: str = NEW_TEXT,
) -> SpecMgrEditResult:
    """Run the approved edit without changing the product process boundary."""
    return asyncio.run(
        apply_specmgr_edit(
            workspace,
            target,
            executable=executable,
            docs_root=DOCS_ROOT,
            replacement=(old_text, new_text),
        )
    )
