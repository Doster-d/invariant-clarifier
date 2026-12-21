"""Synthetic requirement, authority documents and checks for native G2 tests."""

from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType

from invariant_clarification import GeneratedVerificationSet, Observation
from invariant_clarification.atdd_preparation import ExpectedCheck
from invariant_clarification.native_preparation.check_binding import NativeCaseCheck
from invariant_clarification.native_preparation.check_generation import (
    NativeCheckPlan,
    PythonReturnTarget,
    generate_native_check,
)
from invariant_clarification.native_preparation.decision_binding import (
    NativeAuthorityPaths,
    NativeRuleStamp,
    native_approval_section,
)
from invariant_clarification.reqstool_binding import ReqstoolBinding

REQUIREMENT_ID = 'sample-registry:TARGET'
SVC_ID = 'sample-registry:SVC_REMOVE_REPEATS'
NODE_ID = 'checks/test_target.py::test_repeats_are_removed'
_GOAL = NativeCaseCheck(SVC_ID, ExpectedCheck(NODE_ID, 'remove-all-repeats'))
UNIQUE_SVC_ID = 'sample-registry:SVC_UNIQUE_VALUES'
UNIQUE_NODE_ID = 'checks/test_unique.py::test_unique_values_are_unchanged'
_UNIQUE_GOAL = NativeCaseCheck(
    UNIQUE_SVC_ID, ExpectedCheck(UNIQUE_NODE_ID, 'preserve-unique-values')
)
CHANGE_ID = 'remove-repeated-values'
QA_ID = '2026a001-0000-4000-8000-000000000001'
DECISION_ID = '2026a002-0000-4000-8000-000000000002'
REQUIREMENTS = 'requirements.yml'
CASE_PATH = 'software_verification_cases.yml'
AUTHORITY = NativeAuthorityPaths(
    f'native/specifications/qa/en/20/{QA_ID}-repeated-values.md',
    f'native/specifications/dec/en/20/{DECISION_ID}-repeated-values.md',
    f'openspec/changes/{CHANGE_ID}/tasks.md',
    REQUIREMENTS,
    CASE_PATH,
)
PREDICATE = 'checks/test_target.predicate.cel'
TARGET_PATH = 'native_target.py'
TARGET_SOURCE = b'def remove_repeats(items):\n    return list(dict.fromkeys(items))\n'
BINDING = ReqstoolBinding(
    REQUIREMENT_ID,
    '2.10.3',
    'Remove every occurrence of each repeated value.',
    ((SVC_ID, '1.0.4'), (UNIQUE_SVC_ID, '3.2.1')),
)
_REQUIREMENT_BLOB = b"""metadata: {urn: sample-registry, variant: system, title: Sample}
requirements:
  - id: TARGET
    title: Remove repeated values
    significance: shall
    description: Remove every occurrence of each repeated value.
    categories: [functional-suitability]
    revision: "2.10.3"
"""
CASES_BLOB = b"""cases:
  - id: SVC_REMOVE_REPEATS
    requirement_ids: [TARGET]
    title: Remove every copy of a repeated value
    verification: automated-test
    revision: "1.0.4"
  - id: SVC_UNIQUE_VALUES
    requirement_ids: [TARGET]
    title: Preserve unique values
    verification: automated-test
    revision: "3.2.1"
"""
REGISTRY_FILES = MappingProxyType(
    {REQUIREMENTS: _REQUIREMENT_BLOB, CASE_PATH: CASES_BLOB}
)
_CASES = (
    (_GOAL, (1, 2, 2, 3)),
    (_UNIQUE_GOAL, (1, 3)),
)


def install_files(root: Path, files: Mapping[str, bytes]) -> None:
    """Write the selected inputs into the disposable pytest target."""
    for path, blob in files.items():
        output = root / path
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(blob)


def build_plans(verification: GeneratedVerificationSet) -> tuple[NativeCheckPlan, ...]:
    """Generate one mismatch and one passing check against the same rule."""
    target = PythonReturnTarget('native_target', 'remove_repeats')
    return tuple(
        generate_native_check(
            verification,
            goal,
            target,
            Observation.from_value({'input': list(numbers), 'result': [1, 3]}),
        )
        for goal, numbers in _CASES
    )


def normative_files(
    binding: ReqstoolBinding, stamp: NativeRuleStamp
) -> dict[str, bytes]:
    """Bind the QA, accepted decision and OpenSpec tasks to the check registry."""
    approval_section = native_approval_section(
        CHANGE_ID, QA_ID, binding, rule_stamp=stamp
    )
    return {
        AUTHORITY.qa_path: _spec_blob(
            'qa',
            QA_ID,
            'active',
            '# Which values should be removed?\n',
        ),
        AUTHORITY.decision_path: _spec_blob(
            'dec',
            DECISION_ID,
            'accepted',
            f'# Remove every copy\n\n## Decision Outcome\n\n{approval_section}\n',
        ),
        AUTHORITY.tasks_path: (
            '# Tasks\n\n## 1. Implementation\n\n- [ ] 1.1 Apply the approved rule.\n\n'
            '## Reqstool sources\n\n'
            f'- [{REQUIREMENT_ID}](../../../{REQUIREMENTS})\n'
            f'- [{SVC_ID}](../../../{CASE_PATH})\n'
            f'- [{UNIQUE_SVC_ID}](../../../{CASE_PATH})\n'
        ).encode(),
    }


def _spec_blob(kind: str, document_id: str, status: str, body: str) -> bytes:
    return (
        '---\n'
        "created: '2026-01-01T00:00:00.000Z'\n"
        f'id: {document_id}\n'
        f'status: {status}\n'
        f'type: {kind}\n'
        "updated: '2026-01-01T00:00:00.000Z'\n"
        'version: 1.0.0\n'
        f'---\n\n{body}'
    ).encode()
