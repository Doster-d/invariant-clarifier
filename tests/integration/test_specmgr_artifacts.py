"""Exercise approved body edits against a disposable native SpecMgr workspace."""

import asyncio
import subprocess
from dataclasses import replace
from hashlib import sha256
from os import defpath, getenv
from pathlib import Path

import pytest

from invariant_clarification.specmgr_artifacts import (
    AuthorizedSpecMgrTarget,
    SpecMgrArtifactError,
    SpecMgrEditResult,
    apply_specmgr_edit,
)

_DOC_ID = '2026a002-0000-4000-8000-000000000002'
_OLD_TEXT = 'Keep exactly one copy.'
_NEW_TEXT = 'Keep the first copy only.'
_DEC = 'dec'
_REVISION = '1.0.0'
_UNUSED_EXECUTABLE = Path('/usr/bin/specmgr')
_DOCS_ROOT = Path('native/specifications')
_DEC_BODY = """\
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
_QA_BODY = """\
# Preserve one copy

## General

### Introduction

This fixture exercises a native QA edit.

### Raw Requirements

Remove repeated values.

## Elicitation Context

## Functional Suitability

> **1.0010**: How many copies should be kept?

Keep exactly one copy.

## Performance Efficiency

## Compatibility

## Interaction Capability

## Reliability

## Security

## Maintainability

## Flexibility

## Safety
"""


@pytest.fixture(scope='module')
def native_executable() -> Path:
    """Use the pinned installation; CI must exercise the native binary."""
    executable = Path.home() / '.local/bin/specmgr'
    if not executable.is_file():
        if getenv('CI'):
            pytest.fail('CI requires the pinned SpecMgr CLI at ~/.local/bin/specmgr')
        pytest.skip('Pinned SpecMgr CLI is unavailable at ~/.local/bin/specmgr')
    version = subprocess.run(  # noqa: S603
        [str(executable), 'version'],
        env={
            'PATH': defpath,
            'PYTHONDONTWRITEBYTECODE': '1',
            'PYTHON_DOTENV_DISABLED': '1',
        },
        capture_output=True,
        check=True,
        text=True,
        timeout=10,
    )
    if version.stdout.strip() != '0.40.0':
        if getenv('CI'):
            pytest.fail('CI requires SpecMgr 0.40.0')
        pytest.skip('Native MCP tests require SpecMgr 0.40.0')
    return executable


def _document(
    workspace: Path,
    kind: str = _DEC,
    *,
    body: str = _DEC_BODY,
    revision: str = _REVISION,
) -> AuthorizedSpecMgrTarget:
    path = workspace / _DOCS_ROOT / kind / 'en' / '20' / f'{_DOC_ID}-sample.md'
    path.parent.mkdir(parents=True, exist_ok=True)
    status = (
        'classification: null\nstatus: accepted' if kind == _DEC else 'status: active'
    )
    version = f'version: {revision}\n' if revision else ''
    file_bytes = (
        '---\n'
        "created: '2026-01-01T00:00:00.000Z'\n"
        f'id: {_DOC_ID}\n'
        f'{status}\n'
        f'type: {kind}\n'
        "updated: '2026-01-01T00:00:00.000Z'\n"
        f'{version}---\n\n{body}'
    ).encode()
    path.write_bytes(file_bytes)
    return AuthorizedSpecMgrTarget(
        kind=kind,
        path=path,
        document_id=_DOC_ID,
        baseline_sha256=sha256(file_bytes).hexdigest(),
    )


def _apply(
    workspace: Path,
    target: AuthorizedSpecMgrTarget,
    *,
    executable: Path = _UNUSED_EXECUTABLE,
    old_text: str = _OLD_TEXT,
    new_text: str = _NEW_TEXT,
) -> SpecMgrEditResult:
    return asyncio.run(
        apply_specmgr_edit(
            workspace,
            target,
            executable=executable,
            docs_root=_DOCS_ROOT,
            replacement=(old_text, new_text),
        )
    )


class TestNativeEdits:
    """Use the real native CLI against an owned synthetic document tree."""

    @pytest.mark.parametrize(('kind', 'body'), [(_DEC, _DEC_BODY), ('qa', _QA_BODY)])
    def test_only_authorized_path_changes(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        native_executable: Path,
        kind: str,
        body: str,
    ) -> None:
        """Use the explicit operator binary and docs root despite ambient overrides."""
        target = _document(tmp_path, kind, body=body)
        decoy = _document(tmp_path / 'decoy', kind, body=body)
        decoy_baseline = decoy.path.read_bytes()
        monkeypatch.setenv('PATH', str(tmp_path / 'decoy/bin'))
        monkeypatch.setenv('SPECMGR_DOCS_DIR', str(tmp_path / 'decoy' / _DOCS_ROOT))
        monkeypatch.setenv('SPECMGR_MCP_TRANSPORT', 'sse')

        report = _apply(
            tmp_path,
            replace(target, path=target.path.relative_to(tmp_path)),
            executable=native_executable,
        )

        edited = target.path.read_bytes()
        assert edited.partition(b'\n---\n')[2] == (
            f'\n{body.replace(_OLD_TEXT, _NEW_TEXT)}'.encode()
        )
        assert decoy.path.read_bytes() == decoy_baseline
        assert report == SpecMgrEditResult(
            target.path, _REVISION, edited, sha256(edited).hexdigest()
        )
        with pytest.raises(SpecMgrArtifactError, match='stale'):
            _apply(tmp_path, target, executable=native_executable)
        assert target.path.read_bytes() == edited

    def test_native_validation_refuses_edit(
        self, tmp_path: Path, native_executable: Path
    ) -> None:
        """The native validator leaves the file byte-identical on error."""
        target = _document(tmp_path)
        baseline = target.path.read_bytes()

        with pytest.raises(SpecMgrArtifactError, match='SpecMgr validation'):
            _apply(
                tmp_path,
                target,
                executable=native_executable,
                old_text='## Decision Outcome',
                new_text='## Unsupported Outcome',
            )

        assert target.path.read_bytes() == baseline

    @pytest.mark.parametrize('different_uuid', [False, True])
    def test_native_uuid_cannot_redirect_edit(
        self, tmp_path: Path, native_executable: Path, *, different_uuid: bool
    ) -> None:
        """Neither an ambiguous UUID nor one at a sibling path can receive the edit."""
        target = _document(tmp_path)
        baseline = target.path.read_bytes()
        sibling = target.path.with_name(f'{_DOC_ID}-alternate.md')
        sibling.write_bytes(baseline)
        if different_uuid:
            target.path.write_bytes(
                baseline.replace(
                    _DOC_ID.encode(), b'2026a003-0000-4000-8000-000000000003'
                )
            )
        approved_bytes = target.path.read_bytes()

        with pytest.raises(SpecMgrArtifactError, match=r'authorized path|UUID'):
            _apply(
                tmp_path,
                replace(target, baseline_sha256=sha256(approved_bytes).hexdigest()),
                executable=native_executable,
            )

        assert sibling.read_bytes() == baseline
        assert target.path.read_bytes() == approved_bytes


class TestApprovalBoundary:
    """Reject invalid inputs before any process or filesystem mutation."""

    @pytest.mark.parametrize('line_ending', ['\r', '\r\n'])
    def test_requires_lf_before_write(self, tmp_path: Path, line_ending: str) -> None:
        """Refuse carriage returns before the native write can normalize them."""
        target = _document(tmp_path)
        baseline = target.path.read_bytes()

        with pytest.raises(SpecMgrArtifactError, match='LF line endings'):
            _apply(
                tmp_path,
                target,
                new_text=f'Keep one copy.{line_ending}Preserve its position.',
            )

        assert target.path.read_bytes() == baseline

    def test_unknown_yaml_is_not_discarded(self, tmp_path: Path) -> None:
        """An otherwise valid artifact with additional metadata remains intact."""
        target = _document(tmp_path)
        baseline = target.path.read_bytes().replace(
            b'---\n\n#', b'audit-owner: preserve this key\n---\n\n#'
        )
        target.path.write_bytes(baseline)

        with pytest.raises(SpecMgrArtifactError, match='unsupported YAML frontmatter'):
            _apply(
                tmp_path,
                replace(target, baseline_sha256=sha256(baseline).hexdigest()),
            )

        assert target.path.read_bytes() == baseline

    @pytest.mark.parametrize(
        ('revision', 'body', 'message'),
        [
            ('', _DEC_BODY, 'revision'),
            (_REVISION, f'{_DEC_BODY}\n{_OLD_TEXT}\n', 'unique'),
            (_REVISION, _DEC_BODY.replace(_OLD_TEXT, 'Different wording.'), 'unique'),
        ],
    )
    def test_requires_revision_and_unique_match(
        self, tmp_path: Path, revision: str, body: str, message: str
    ) -> None:
        """Neither an absent revision nor a non-unique match authorizes a write."""
        target = _document(tmp_path, body=body, revision=revision)
        baseline = target.path.read_bytes()

        with pytest.raises(SpecMgrArtifactError, match=message):
            _apply(tmp_path, target)

        assert target.path.read_bytes() == baseline

    def test_requires_kind_and_digest(self, tmp_path: Path) -> None:
        """A different kind or an empty baseline digest cannot authorize a write."""
        target = _document(tmp_path)
        baseline = target.path.read_bytes()

        with pytest.raises(SpecMgrArtifactError, match='kind'):
            _apply(tmp_path, replace(target, kind='qa'))
        with pytest.raises(SpecMgrArtifactError, match='revision'):
            _apply(tmp_path, replace(target, baseline_sha256=''))

        assert target.path.read_bytes() == baseline

    def test_rejects_outside_and_linked_paths(self, tmp_path: Path) -> None:
        """Neither a symlink nor a hard link can route writes outside the workspace."""
        outside = _document(tmp_path / 'peer')
        baseline = outside.path.read_bytes()
        workspace = tmp_path / 'workspace'
        target = _document(workspace)
        alias = target.path.with_name(f'{_DOC_ID}-link.md')
        alias.symlink_to(outside.path)

        with pytest.raises(SpecMgrArtifactError, match='outside'):
            _apply(workspace, outside)
        with pytest.raises(SpecMgrArtifactError, match='symlink'):
            _apply(workspace, replace(target, path=alias))
        with pytest.raises(SpecMgrArtifactError, match='symlink'):
            _apply(workspace, target)
        assert target.path.read_bytes() == baseline

        target.path.unlink()
        target.path.hardlink_to(outside.path)
        with pytest.raises(SpecMgrArtifactError, match='hard links'):
            _apply(workspace, target)

        assert outside.path.read_bytes() == baseline

    def test_binary_must_be_absolute_and_external(self, tmp_path: Path) -> None:
        """An executable inside the target or resolved from PATH is not authorized."""
        target = _document(tmp_path)
        baseline = target.path.read_bytes()

        for executable in (Path('specmgr'), tmp_path / 'specmgr'):
            with pytest.raises(SpecMgrArtifactError, match='operator-trusted'):
                _apply(tmp_path, target, executable=executable)

        assert target.path.read_bytes() == baseline
