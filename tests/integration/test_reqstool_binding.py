"""Exercise the Reqstool binding against a local, synthetic system registry."""

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from invariant_clarification.reqstool_binding import (
    ReqstoolBindingError,
    resolve_reqstool_binding,
)

_TARGET = 'sample-registry:TARGET'
_ORDER_CASE = 'sample-registry:SVC_ORDER:variant'
_SVCS = 'svcs'
_CLI_TIMEOUT = 15
_REQUIREMENTS = """\
metadata: {urn: sample-registry, variant: system, title: Sample registry}
imports:
  local: [{path: imported}]
requirements:
  - &baseline
    id: TARGET
    title: Target requirement
    significance: shall
    description: Keep the first occurrence of each item.
    categories: [functional-suitability]
    revision: "2.10.3"
  - <<: *baseline
    id: UNCOVERED
  - <<: *baseline
    id: DRAFT
    lifecycle: {state: draft}
  - <<: *baseline
    id: RETIRED
    lifecycle: {state: deprecated, reason: Replaced by TARGET}
"""
_CASES = """\
cases:
  - id: "SVC_ORDER:variant"
    requirement_ids: [TARGET]
    title: Preserve first occurrence order
    verification: automated-test
    revision: "1.0.4"
  - id: SVC_COUNT
    requirement_ids: ["sample-registry:TARGET"]
    title: Collapse repeated items
    verification: automated-test
    revision: "0.12.0"
  - id: SVC_REVIEW
    requirement_ids: [TARGET, UNCOVERED]
    title: Review behavior
    verification: review
    revision: "1.0.0"
  - id: SVC_DRAFT
    requirement_ids: [TARGET, UNCOVERED]
    title: Proposed additional test
    verification: automated-test
    revision: "1.0.0"
    lifecycle: {state: draft}
  - id: SVC_OTHER variant
    requirement_ids: [DRAFT]
    title: Only linked to another requirement
    verification: automated-test
    revision: "1.0.0"
"""
_IMPORTED_REQUIREMENTS = """\
metadata: {urn: imported-registry, variant: external, title: Imported registry}
requirements:
  - id: TARGET
    title: Imported requirement with the same local ID
    significance: shall
    description: Retain every occurrence.
    categories: [functional-suitability]
    revision: "1.0.0"
"""
_IMPORTED_CASES = """\
cases:
  - id: SVC_IMPORTED
    requirement_ids: [TARGET]
    title: Preserve every occurrence
    verification: automated-test
    revision: "1.0.0"
"""
_ANNOTATIONS = """\
requirement_annotations:
  tests:
    SVC_COUNT:
      - elementKind: METHOD
        fullyQualifiedName: test_duplicates.test_count
"""


def _reqstool_output(executable: str, registry: Path, *arguments: str) -> str:
    completed = subprocess.run(  # noqa: S603
        [executable, *arguments],
        cwd=registry,
        capture_output=True,
        check=False,
        text=True,
        timeout=_CLI_TIMEOUT,
    )
    assert completed.returncode == 0, completed.stderr or completed.stdout
    return completed.stdout


@pytest.fixture(scope='module')
def native_output(tmp_path_factory: pytest.TempPathFactory) -> str:
    """Export the real registry with an annotation for only one required SVC."""
    executable = shutil.which('reqstool')
    if executable is None:
        pytest.skip('Reqstool 1.1.0 is installed by the quality CI job')
    registry = tmp_path_factory.mktemp('registry')
    version = _reqstool_output(executable, registry, '--version')
    assert version.splitlines()[0] == '1.1.0'
    (registry / 'imported').mkdir()
    for relative_path, text in {
        'requirements.yml': _REQUIREMENTS,
        'software_verification_cases.yml': _CASES,
        'imported/requirements.yml': _IMPORTED_REQUIREMENTS,
        'imported/software_verification_cases.yml': _IMPORTED_CASES,
        'reqstool_config.yml': 'resources: {annotations: annotations.yml}\n',
        'annotations.yml': _ANNOTATIONS,
    }.items():
        (registry / relative_path).write_text(text, encoding='utf-8')
    _reqstool_output(executable, registry, 'validate', 'local', '-p', '.')
    return _reqstool_output(
        executable,
        registry,
        'export',
        '--no-filters',
        'local',
        '-p',
        '.',
    )


@pytest.fixture
def native_export(native_output: str) -> dict[str, Any]:
    """Decode the native JSON for each case without sharing mutable state."""
    return json.loads(native_output)


@pytest.mark.parametrize('reverse_order', [False, True])
def test_derive_every_effective_automated_case(
    native_export: dict[str, Any],
    *,
    reverse_order: bool,
) -> None:
    """Partial annotations and map order do not change the required SVC set."""
    assert set(native_export['annotations']['tests']) == {'sample-registry:SVC_COUNT'}
    cases = native_export[_SVCS]
    assert 'sample-registry:SVC_OTHER variant' in cases
    if reverse_order:
        native_export[_SVCS] = dict(reversed(cases.items()))

    binding = resolve_reqstool_binding(native_export, _TARGET)

    assert (
        binding.requirement_id,
        binding.requirement_revision,
        binding.description,
    ) == (_TARGET, '2.10.3', 'Keep the first occurrence of each item.')
    assert binding.svc_ids == ('sample-registry:SVC_COUNT', _ORDER_CASE)
    assert binding.svc_revisions == (
        ('sample-registry:SVC_COUNT', '0.12.0'),
        (_ORDER_CASE, '1.0.4'),
    )


@pytest.mark.parametrize(
    ('requirement_id', 'diagnostic'),
    [
        ('TARGET', 'fully qualified'),
        ('sample-registry:ABSENT', 'not found'),
        ('sample-registry:DRAFT', 'not effective'),
        ('sample-registry:RETIRED', 'not effective'),
        ('sample-registry:UNCOVERED', 'no effective automated'),
    ],
)
def test_reject_ineligible_requirement(
    native_export: dict[str, Any],
    requirement_id: str,
    diagnostic: str,
) -> None:
    """Reject absent, unapproved and effectively uncovered requirements."""
    with pytest.raises(ReqstoolBindingError, match=diagnostic):
        resolve_reqstool_binding(native_export, requirement_id)


def test_reject_present_imported_requirement(native_export: dict[str, Any]) -> None:
    """Resolve only root requirements even when an approved import has coverage."""
    imported_id = 'imported-registry:TARGET'
    requirement = native_export['requirements'][imported_id]
    case = native_export[_SVCS]['imported-registry:SVC_IMPORTED']
    assert requirement['lifecycle']['state'] == 'effective'
    assert case['requirement_ids'] == [imported_id]

    with pytest.raises(ReqstoolBindingError, match='does not belong'):
        resolve_reqstool_binding(native_export, imported_id)


@pytest.mark.parametrize(
    ('path', 'replacement', 'diagnostic'),
    [
        pytest.param(
            ('requirements', _TARGET, 'revision', 'major'),
            '2',
            'malformed requirement',
            id='string-revision',
        ),
        pytest.param(
            (_SVCS, _ORDER_CASE, 'id'),
            'SVC_COUNT',
            'SVC identity',
            id='ambiguous-case-identity',
        ),
        pytest.param(
            (_SVCS, _ORDER_CASE, 'id'),
            '',
            'malformed Reqstool export',
            id='empty-case-identity',
        ),
        pytest.param(
            (_SVCS, _ORDER_CASE, 'requirement_ids'),
            ['TARGET'],
            'malformed Reqstool export',
            id='unqualified-case-link',
        ),
        pytest.param(
            ('metadata', 'filtered'),
            True,
            'filtered export',
            id='filtered-export',
        ),
    ],
)
def test_reject_invalid_export_binding(
    native_export: dict[str, Any],
    path: tuple[str, ...],
    replacement: object,
    diagnostic: str,
) -> None:
    """Malformed identity, revision and filter metadata must fail closed."""
    entry = native_export
    for key in path[:-1]:
        entry = entry[key]
    entry[path[-1]] = replacement
    with pytest.raises(ReqstoolBindingError, match=diagnostic):
        resolve_reqstool_binding(native_export, _TARGET)
