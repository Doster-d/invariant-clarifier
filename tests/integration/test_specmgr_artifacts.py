"""Exercise approved body edits against a disposable native SpecMgr workspace."""

import subprocess
from dataclasses import dataclass, replace
from functools import partialmethod
from hashlib import sha256
from os import defpath, getenv
from pathlib import Path
from shutil import which
from unittest.mock import AsyncMock

import pytest
from fastmcp import Client
from tests.integration import specmgr_fixtures as fixtures

from invariant_clarification.specmgr_artifacts import (
    AuthorizedSpecMgrTarget,
    SpecMgrArtifactError,
    SpecMgrEditResult,
)

_SPECMGR_VERSION = '0.40.0'
_PRIVATE_TOOL_TEXT = 'raw native response must stay private'
_TOOL_CALL = Client.call_tool_mcp
_CALL_METHOD = 'call_tool_mcp'
_LIST = 'list_dec'
_GET = 'get_dec'
_RESULT_FIELD = 'result'
_QA_BODY = """\
# Preserve one copy

## General

### Introduction

This fixture exercises a native QA edit.

### Raw Requirements

Remove repeated values.

## Elicitation Context

## Functional Suitability

> **1.0010**: Which café values should we preserve  exactly?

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
def native_executable(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Resolve and verify the pinned CLI once outside any target workspace."""
    override = getenv('SPECMGR_EXECUTABLE')
    if override and not Path(override).is_absolute():
        pytest.fail('SPECMGR_EXECUTABLE must be an absolute path')
    discovered = which(override or 'specmgr')
    if discovered is None:
        if override or getenv('CI'):
            pytest.fail('Pinned SpecMgr CLI must be executable')
        pytest.skip('Pinned SpecMgr CLI is unavailable on PATH')
    executable = Path(discovered).resolve(strict=True)
    home = tmp_path_factory.mktemp('specmgr-version')
    version = subprocess.run(  # noqa: S603
        [str(executable), 'version'],
        cwd=home,
        env={
            'HOME': str(home),
            'PATH': defpath,
            'PYTHONDONTWRITEBYTECODE': '1',
            'PYTHON_DOTENV_DISABLED': '1',
        },
        capture_output=True,
        check=False,
        text=True,
        timeout=10,
    )
    if version.returncode != 0 or version.stdout.strip() != _SPECMGR_VERSION:
        pytest.fail(f'Native MCP tests require SpecMgr {_SPECMGR_VERSION}')
    return executable


@dataclass(frozen=True, slots=True, kw_only=True)
class _ReplyFault:
    tool: str
    after_edit: bool
    rejected: bool = False
    raw: bool = False
    response: dict[str, object] | None = None
    message: str

    def matches_edit_state(self, target: AuthorizedSpecMgrTarget) -> bool:
        edited = sha256(target.path.read_bytes()).hexdigest() != target.baseline_sha256
        return edited is self.after_edit


async def _corrupt_reply(
    client: Client,
    name: str,
    arguments: dict[str, object],
    *,
    target: AuthorizedSpecMgrTarget,
    fault: _ReplyFault,
):
    reply = await _TOOL_CALL(client, name, arguments)
    if name != fault.tool or not fault.matches_edit_state(target):
        return reply
    if fault.raw:
        if arguments.get('raw') is True:
            reply.content.clear()
        return reply
    block = reply.content[0]
    assert block.type == 'text'
    block.text = _PRIVATE_TOOL_TEXT
    reply.structured_content = fault.response
    reply.is_error = fault.rejected
    return reply


@dataclass(frozen=True, slots=True, kw_only=True)
class _DiskFault:
    after_edit: bool
    suffix: bytes | None
    message: str


async def _alter_disk(
    client: Client,
    name: str,
    arguments: dict[str, object],
    *,
    path: Path,
    fault: _DiskFault,
):
    reply = await _TOOL_CALL(client, name, arguments)
    if name == _GET and arguments.get('raw') is True:
        edited = fixtures.NEW_TEXT in path.read_text(encoding='utf-8')
        if edited is fault.after_edit:
            if fault.suffix is None:
                path.unlink()
            else:
                path.write_bytes(path.read_bytes() + fault.suffix)
    return reply


class TestNativeEdits:
    """Use the real native CLI against an owned synthetic document tree."""

    @pytest.mark.parametrize(
        ('kind', 'body'), [(fixtures.DEC, fixtures.DEC_BODY), ('qa', _QA_BODY)]
    )
    def test_only_authorized_path_changes(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        native_executable: Path,
        kind: str,
        body: str,
    ) -> None:
        """Use the explicit operator binary and docs root despite ambient overrides."""
        target = fixtures.document(tmp_path, kind, body=body)
        decoy = fixtures.document(tmp_path / 'decoy', kind, body=body)
        decoy_baseline = decoy.path.read_bytes()
        monkeypatch.setenv('PATH', str(tmp_path / 'decoy/bin'))
        monkeypatch.setenv(
            'SPECMGR_DOCS_DIR', str(tmp_path / 'decoy' / fixtures.DOCS_ROOT)
        )
        monkeypatch.setenv('SPECMGR_MCP_TRANSPORT', 'sse')

        report = fixtures.apply(
            tmp_path,
            replace(target, path=target.path.relative_to(tmp_path)),
            executable=native_executable,
        )

        edited = target.path.read_bytes()
        assert edited.partition(b'\n---\n')[2] == (
            f'\n{body.replace(fixtures.OLD_TEXT, fixtures.NEW_TEXT)}'.encode()
        )
        assert decoy.path.read_bytes() == decoy_baseline
        assert report == SpecMgrEditResult(
            target.path, fixtures.REVISION, edited, sha256(edited).hexdigest()
        )
        with pytest.raises(SpecMgrArtifactError, match='stale'):
            fixtures.apply(tmp_path, target, executable=native_executable)
        assert target.path.read_bytes() == edited

    def test_native_accepts_escaped_quoted_metadata(
        self, tmp_path: Path, native_executable: Path
    ) -> None:
        """A YAML-escaped scalar still represents the approved native metadata."""
        target = fixtures.document(tmp_path)
        baseline = target.path.read_bytes().replace(
            b'status: accepted', rb'status: "accep\x74ed"'
        )
        target.path.write_bytes(baseline)
        approved = replace(target, baseline_sha256=sha256(baseline).hexdigest())

        report = fixtures.apply(tmp_path, approved, executable=native_executable)

        assert b'\nstatus: accepted\n' in report.file_bytes
        assert b'\nKeep the first copy only.\n' in report.file_bytes
        assert report.file_bytes == target.path.read_bytes()

    def test_native_validation_refuses_edit(
        self, tmp_path: Path, native_executable: Path
    ) -> None:
        """The native validator leaves the file byte-identical on error."""
        target = fixtures.document(tmp_path)
        baseline = target.path.read_bytes()

        with pytest.raises(SpecMgrArtifactError, match='SpecMgr validation'):
            fixtures.apply(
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
        target = fixtures.document(tmp_path)
        baseline = target.path.read_bytes()
        sibling = target.path.with_name(f'{fixtures.DOC_ID}-alternate.md')
        sibling.write_bytes(baseline)
        if different_uuid:
            target.path.write_bytes(
                baseline.replace(
                    fixtures.DOC_ID.encode(), b'2026a003-0000-4000-8000-000000000003'
                )
            )
        approved_bytes = target.path.read_bytes()

        with pytest.raises(SpecMgrArtifactError, match=r'authorized path|UUID'):
            fixtures.apply(
                tmp_path,
                replace(target, baseline_sha256=sha256(approved_bytes).hexdigest()),
                executable=native_executable,
            )

        assert sibling.read_bytes() == baseline
        assert target.path.read_bytes() == approved_bytes

    @pytest.mark.parametrize(
        'fault',
        [
            _ReplyFault(
                tool=_LIST,
                after_edit=False,
                rejected=True,
                message='path lookup:.*rejected',
            ),
            _ReplyFault(
                tool=_LIST,
                after_edit=False,
                rejected=False,
                message='path lookup:.*malformed success',
            ),
            _ReplyFault(
                tool=_GET,
                after_edit=True,
                rejected=False,
                message=(
                    'post-edit verification.*discard.*metadata read:.*malformed success'
                ),
            ),
            _ReplyFault(
                tool=_LIST,
                after_edit=False,
                response={'results': {}, 'total': 1},
                message='path lookup:.*malformed success',
            ),
            _ReplyFault(
                tool=_LIST,
                after_edit=False,
                response={'results': [fixtures.DOC_ID], 'total': 1},
                message='unique authorized path',
            ),
            _ReplyFault(
                tool=_GET,
                after_edit=False,
                response={_RESULT_FIELD: {'frontmatter': None}},
                message='metadata read:.*malformed success',
            ),
            _ReplyFault(
                tool=_GET,
                after_edit=False,
                response={
                    _RESULT_FIELD: {
                        'frontmatter': {
                            'type': fixtures.DEC,
                            'id': fixtures.DOC_ID,
                            'version': '2.0.0',
                        },
                    },
                },
                message='kind, UUID or revision does not match approval',
            ),
            _ReplyFault(
                tool=_GET,
                after_edit=False,
                raw=True,
                message='body read:.*exact body',
            ),
            _ReplyFault(
                tool='edit',
                after_edit=True,
                response={_RESULT_FIELD: None},
                message='edit:.*malformed success.*discard',
            ),
            _ReplyFault(
                tool='edit',
                after_edit=True,
                response={_RESULT_FIELD: {'updated': None}},
                message='edit:.*malformed success.*discard',
            ),
            _ReplyFault(
                tool='edit',
                after_edit=True,
                response={_RESULT_FIELD: {'updated': '2026-04-04T00:00:00.000Z'}},
                message=(
                    'post-edit verification.*discard.*unexpected document frontmatter'
                ),
            ),
        ],
    )
    def test_native_response_refusal_is_safe(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        native_executable: Path,
        fault: _ReplyFault,
    ) -> None:
        """Distinguish refused and malformed replies without exposing their content."""
        target = fixtures.document(tmp_path)
        bad_call = partialmethod(_corrupt_reply, target=target, fault=fault)
        monkeypatch.setattr(Client, _CALL_METHOD, bad_call)
        with pytest.raises(SpecMgrArtifactError, match=fault.message) as error:
            fixtures.apply(tmp_path, target, executable=native_executable)

        assert _PRIVATE_TOOL_TEXT not in str(error.value)
        assert fault.matches_edit_state(target)

    def test_interrupted_lookup_can_be_retried(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        native_executable: Path,
    ) -> None:
        """An interrupted lookup keeps the approval usable without exposing content."""
        target = fixtures.document(tmp_path)
        baseline = target.path.read_bytes()
        failed_call = AsyncMock(side_effect=RuntimeError(_PRIVATE_TOOL_TEXT))
        monkeypatch.setattr(Client, _CALL_METHOD, failed_call)
        with pytest.raises(
            SpecMgrArtifactError, match='tool call did not complete'
        ) as error:
            fixtures.apply(tmp_path, target, executable=native_executable)

        assert _PRIVATE_TOOL_TEXT not in str(error.value)
        assert target.path.read_bytes() == baseline

        monkeypatch.setattr(Client, _CALL_METHOD, _TOOL_CALL)
        report = fixtures.apply(tmp_path, target, executable=native_executable)
        assert b'\nKeep the first copy only.\n' in report.file_bytes


class TestNativeDiskState:
    """Keep MCP's verified snapshot bound to the bytes actually on disk."""

    @pytest.mark.parametrize(
        'fault',
        [
            _DiskFault(after_edit=False, suffix=b'unapproved\n', message='stale'),
            _DiskFault(
                after_edit=True,
                suffix=b'unapproved\n',
                message='discard.*did not persist the exact approved edit',
            ),
            _DiskFault(after_edit=True, suffix=None, message='discard the workspace'),
        ],
    )
    def test_disk_drift_is_not_reported_as_success(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        native_executable: Path,
        fault: _DiskFault,
    ) -> None:
        """Recheck disk after native reads, before mutation and reporting success."""
        target = fixtures.document(tmp_path)
        baseline = target.path.read_bytes()
        corrupt_disk = partialmethod(_alter_disk, path=target.path, fault=fault)
        monkeypatch.setattr(Client, _CALL_METHOD, corrupt_disk)

        with pytest.raises(SpecMgrArtifactError, match=fault.message):
            fixtures.apply(tmp_path, target, executable=native_executable)

        if fault.suffix is None:
            assert not target.path.exists()
        elif fault.after_edit:
            disk = target.path.read_bytes()
            assert disk.endswith(b'\n\nSynthetic acceptance fixture.\nunapproved\n')
            assert b'\nKeep the first copy only.\n' in disk
        else:
            assert target.path.read_bytes() == baseline + fault.suffix
