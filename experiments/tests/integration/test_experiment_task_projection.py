# flake8: noqa: WPS202, WPS210, WPS214, WPS218, WPS226, WPS237
"""Exercise the local experiment bundle command and its file boundary."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml

_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE = _ROOT / 'tests' / 'fixtures' / 'experiment_task'
_CARD = 'participant/developer-card.md'
_CONTEXT = 'harbor/environment/workspace/context.txt'
_MANIFEST = 'delivery_contract.json'
_MANIFEST_FIELD = 'manifest'
_SWT_BENCH_SOURCE = 'source/swt-bench.json'
_SWE_CLAR_SOURCE = 'source/swe-clar.json'
_CANARY = b'kt03-synthetic-verifier-canary-731'
_UTF8 = 'utf-8'
_REJECTION_PREFIX = 'Invalid experiment bundle'
_METADATA_REJECTION = ' metadata or references'
_AGENT = 'agent'
_AGENT_FILES = frozenset(
    (
        'instruction.md',
        'environment/Dockerfile',
        'environment/workspace/context.txt',
    )
)


@dataclass(frozen=True)
class _Case:
    bundle: Path
    output: Path

    def project(self, role: str = _AGENT) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603
            (
                sys.executable,
                '-m',
                'invariant_clarification_experiments.task',
                'project',
                str(self.bundle),
                role,
                str(self.output),
            ),
            capture_output=True,
            cwd=_ROOT,
            text=True,
            check=False,
        )

    def assert_rejected(self, reason: str = '') -> None:
        invocation = self.project()
        assert invocation.returncode == 1, invocation.stderr
        if reason:
            assert invocation.stderr == f'{_REJECTION_PREFIX}{reason}\n'
        assert not self.output.exists()

    def allow(self, source: str, destination: str) -> None:
        input_path = self.bundle / 'input.yaml'
        document = yaml.safe_load(input_path.read_text(encoding=_UTF8))
        digest = hashlib.sha256((self.bundle / source).read_bytes())
        checksum = f'sha256:{digest.hexdigest()}'
        for entry in document['files']:
            if entry['source'] == _CONTEXT:
                entry.update(source=source, destination=destination, sha256=checksum)
        input_path.write_text(yaml.safe_dump(document), encoding=_UTF8)
        self._rehash(source, checksum)

    def as_method_check(self) -> None:
        record = json.loads((self.bundle / _SWT_BENCH_SOURCE).read_bytes())
        record['dataset'] = 'SWE-Clar'
        source = json.dumps(record).encode()
        (self.bundle / _SWT_BENCH_SOURCE).unlink()
        (self.bundle / _SWE_CLAR_SOURCE).write_bytes(source)
        manifest_path = self.bundle / _MANIFEST
        delivery = json.loads(manifest_path.read_bytes())
        delivery.update(sample='method-check', source_ref=_SWE_CLAR_SOURCE)
        delivery['provenance']['dataset'] = 'SWE-Clar'
        delivery[_MANIFEST_FIELD].pop(_SWT_BENCH_SOURCE)
        checksum = hashlib.sha256(source).hexdigest()
        delivery[_MANIFEST_FIELD][_SWE_CLAR_SOURCE] = f'sha256:{checksum}'
        manifest_path.write_text(json.dumps(delivery), encoding=_UTF8)

    def add_link(self, kind: str) -> None:
        context = self.bundle / _CONTEXT
        sentinel = self.bundle.parent / 'outside.txt'
        sentinel.write_bytes(context.read_bytes())
        context.unlink()
        if kind == 'symlink':
            context.symlink_to(sentinel)
        else:
            context.hardlink_to(sentinel)

    def inventory(self, *, output: bool = False) -> set[str]:
        root = self.output if output else self.bundle
        return {
            path.relative_to(root).as_posix()
            for path in root.rglob('*')
            if path.is_file()
        }

    def add_compose(self) -> None:
        """Add a manifest-backed evaluator-only Compose file."""
        relative = 'harbor/environment/docker-compose.yaml'
        path = self.bundle / relative
        path.write_text('services:\n  main:\n    network_mode: none\n', encoding=_UTF8)
        report_path = self.bundle / _MANIFEST
        report = json.loads(report_path.read_bytes())
        report[_MANIFEST_FIELD][relative] = (
            f'sha256:{hashlib.sha256(path.read_bytes()).hexdigest()}'
        )
        report_path.write_text(json.dumps(report), encoding=_UTF8)

    def _rehash(self, source: str, checksum: str) -> None:
        manifest_path = self.bundle / _MANIFEST
        report = json.loads(manifest_path.read_bytes())
        report['manifest'][source] = checksum
        digest = hashlib.sha256((self.bundle / 'input.yaml').read_bytes())
        report['manifest']['input.yaml'] = f'sha256:{digest.hexdigest()}'
        manifest_path.write_text(json.dumps(report), encoding=_UTF8)


@pytest.fixture
def case(tmp_path: Path) -> _Case:
    """Provide an isolated copy of the complete public fixture."""
    return _Case(shutil.copytree(_FIXTURE, tmp_path / 'bundle'), tmp_path / 'out')


@pytest.mark.parametrize(
    ('role', 'allowed', 'method_check'),
    [
        (_AGENT, _AGENT_FILES, False),
        (_AGENT, _AGENT_FILES, True),
        ('developer', frozenset((_CARD,)), False),
        ('evaluator', None, False),
    ],
)
def test_projection_matches_role(
    case: _Case, role: str, allowed: frozenset[str] | None, *, method_check: bool
) -> None:
    """Every role receives exactly its own files and no transformed bytes."""
    if method_check:
        case.as_method_check()
    expected = case.inventory() if allowed is None else allowed
    invocation = case.project(role)
    assert invocation.returncode == 0, invocation.stderr
    assert case.inventory(output=True) == expected
    source = case.bundle / 'harbor' if role == _AGENT else case.bundle
    for path in expected:
        copied = (case.output / path).read_bytes()
        assert copied == (source / path).read_bytes()
        if role != 'evaluator':
            assert _CANARY not in copied
    if role == 'evaluator' and os.name == 'posix':
        assert os.access(case.output / 'harbor/tests/test.sh', os.X_OK)


def test_optional_compose_is_evaluator_only(case: _Case) -> None:
    """Manifest-backed Compose stays out of agent and developer projections."""
    relative = 'harbor/environment/docker-compose.yaml'
    case.add_compose()

    agent = case.project()
    assert agent.returncode == 0, agent.stderr
    assert relative not in case.inventory(output=True)
    shutil.rmtree(case.output)

    developer = case.project('developer')
    assert developer.returncode == 0, developer.stderr
    assert relative not in case.inventory(output=True)
    shutil.rmtree(case.output)

    evaluator = case.project('evaluator')
    assert evaluator.returncode == 0, evaluator.stderr
    assert relative in case.inventory(output=True)
    shutil.rmtree(case.output)

    report_path = case.bundle / _MANIFEST
    report = json.loads(report_path.read_bytes())
    report[_MANIFEST_FIELD].pop(relative)
    report_path.write_text(json.dumps(report), encoding=_UTF8)
    case.assert_rejected(': manifest-inventory-mismatch')


@pytest.mark.parametrize(
    ('defect', 'path', 'reason'),
    [
        ('missing', _CONTEXT, ''),
        ('missing', _SWT_BENCH_SOURCE, ''),
        ('extra', 'harbor/environment/workspace/extra.txt', ''),
        ('unindexed', 'source/evidence/unindexed.txt', ': manifest-inventory-mismatch'),
        ('competing', _SWE_CLAR_SOURCE, ': multiple-source-records'),
        ('modified', _CONTEXT, ''),
        ('symlink', _CONTEXT, ''),
        ('hardlink', _CONTEXT, ''),
        ('extra-directory', 'solution', ''),
    ],
)
def test_inventory_defects_prevent_projection(
    case: _Case, defect: str, path: str, reason: str
) -> None:
    """No output survives a bundle that violates file integrity."""
    target = case.bundle / path
    match defect:
        case 'missing':
            target.unlink()
        case 'extra' | 'unindexed' | 'competing':
            target.write_text('unexpected', encoding=_UTF8)
        case 'modified':
            target.write_text('different', encoding=_UTF8)
        case 'extra-directory':
            target.mkdir()
        case _:
            case.add_link(defect)
    case.assert_rejected(reason)


@pytest.mark.parametrize(
    ('source', 'destination', 'reason'),
    [
        (_CARD, 'environment/workspace/context.txt', ': agent-allowlist-mismatch'),
        (_CONTEXT, '../private.txt', _METADATA_REJECTION),
        (_CONTEXT, None, _METADATA_REJECTION),
        (_CONTEXT, 'instruction.md', ': conflicting-agent-paths'),
        (_CONTEXT, 'environment/workspace/../private.txt', _METADATA_REJECTION),
        (_CONTEXT, 'environment/workspace/.git/config', ': forbidden-agent-path'),
    ],
)
def test_rejects_forbidden_allowlist_paths(
    case: _Case,
    source: str,
    destination: str | None,
    reason: str,
) -> None:
    """A rehashed allowlist must not override role or file boundaries."""
    case.allow(source, destination or case.output.as_posix())
    case.assert_rejected(reason)


@pytest.mark.parametrize(
    ('payload', 'reason'),
    [
        (None, ': private-content-duplicate'),
        (b'opaque\x00', ': opaque-agent-file'),
        (b'!<arch>\n', ': archive-agent-file'),
    ],
)
def test_rejects_private_or_opaque_agent_bytes(
    case: _Case, payload: bytes | None, reason: str
) -> None:
    """A valid digest is not permission to export protected or opaque data."""
    reviewed = (case.bundle / _CARD).read_bytes() if payload is None else payload
    (case.bundle / _CONTEXT).write_bytes(reviewed)
    case.allow(_CONTEXT, 'environment/workspace/context.txt')
    case.assert_rejected(reason)


def test_does_not_overwrite_existing_projection(case: _Case) -> None:
    """Existing files cannot be mixed into another role's projection."""
    case.output.mkdir()
    sentinel = case.output / 'existing.txt'
    sentinel.write_text('keep', encoding=_UTF8)
    invocation = case.project()
    assert invocation.returncode == 1, invocation.stderr
    assert sentinel.read_text(encoding=_UTF8) == 'keep'
