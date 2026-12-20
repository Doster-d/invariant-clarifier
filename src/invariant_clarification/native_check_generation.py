"""Plan native CEL files and one external pytest return check without workspace I/O."""

import json
import re
from dataclasses import dataclass
from keyword import iskeyword
from pathlib import PurePosixPath
from types import MappingProxyType
from unicodedata import normalize

import invariant_clarification as invariant
from invariant_clarification._reqstool_export import QUALIFIED_PATTERN
from invariant_clarification.domain.errors import fail
from invariant_clarification.domain.frozen import mutable_json
from invariant_clarification.native_check_binding import NativeCaseCheck

_RETURN_FIELDS = frozenset(('input', 'result'))
_TEST_PATH = re.compile(r'(?:\w[\w.-]*/)*(?:test_\w+|\w+_test)\.py', re.ASCII)
_WRAPPER = '''\
"""Check the project's return observation against the approved CEL oracle."""

from importlib import import_module
from json import loads
from pathlib import Path

from reqstool_python_decorators.decorators.decorators import SVCs

from invariant_clarification import Observation, OracleCandidate, evaluate_candidate
from invariant_clarification.atdd_preparation import (
    OracleMismatch,
    require_oracle_match,
)


def _read_cel(kind: str) -> str:
    return Path(__file__).with_suffix('.' + kind + '.cel').read_bytes().decode('utf-8')


@SVCs({svc_id!a})
def {test_name}() -> None:
    """Evaluate one actual return without substituting the approved example result."""
    candidate = OracleCandidate(
        candidate_id={candidate_id!a},
        interpretation={interpretation!a},
        property_revision={property_revision},
        scope={scope!a},
        required_data={required_data!a},
        applicability_expression=_read_cel('applicability'),
        sufficiency_expression=_read_cel('sufficiency'),
        predicate_expression=_read_cel('predicate'),
    )
    input_json = {input_json!a}
    argument = loads(input_json)
    try:
        target = getattr(import_module({module!a}), {function!a})
        actual = target(argument)
        # The target can mutate its argument; preserve the original input.
        observation = Observation.from_value(
            {{'input': loads(input_json), 'result': actual}},
        )
    except OracleMismatch as error:
        raise RuntimeError('Python return observation failed') from error
    require_oracle_match(
        evaluate_candidate(candidate, observation),
        mismatch_id={cel_id!a},
    )
'''


class NativeCheckGenerationError(ValueError):
    """The approved inputs do not describe a supported native check."""


def _python_identifier(name: str) -> bool:
    normalized = normalize('NFKC', name)
    return name == normalized and name.isidentifier() and not iskeyword(name)


@dataclass(frozen=True, slots=True)
class PythonReturnTarget:
    """Caller-approved project function accepting one positional JSON value.

    Identifier validation is not authorization. The caller must establish target
    provenance and provision the import path in the external execution environment.
    """

    module: str
    function: str

    def __post_init__(self) -> None:
        """Reject non-identifier module components and function names."""
        if not isinstance(self.module, str) or not all(
            _python_identifier(part) for part in self.module.split('.')
        ):
            fail(
                NativeCheckGenerationError, 'Python target module identifiers required'
            )
        if not isinstance(self.function, str) or not _python_identifier(self.function):
            fail(
                NativeCheckGenerationError, 'Python target function identifier required'
            )


@dataclass(frozen=True, slots=True)
class NativeCheckPlan:
    """Files and traceability for one approved native verification case."""

    goal: NativeCaseCheck
    requirement_id: str
    requirement_revision: int
    rule_scope: str
    required_data: tuple[str, ...]
    files: MappingProxyType[str, bytes]


def generate_native_check(
    verification_set: invariant.GeneratedVerificationSet,
    goal: NativeCaseCheck,
    target: PythonReturnTarget,
    example: invariant.Observation,
) -> NativeCheckPlan:
    """Plan one pytest function and its three sibling CEL expressions.

    The approved example must contain exactly ``input`` and ``result`` and must
    satisfy the approved CEL. The test reproduces only the example's input,
    retaining JSON object key order for order-sensitive Python functions.
    Generation does not import the target or write files.
    """
    test_path, test_name = _test_location(goal.check.node_id)
    if not re.fullmatch(QUALIFIED_PATTERN, verification_set.requirement_id):
        fail(NativeCheckGenerationError, 'qualified requirement ID required')
    if goal.svc_id not in verification_set.svc_ids or not re.fullmatch(
        QUALIFIED_PATTERN, goal.svc_id
    ):
        fail(NativeCheckGenerationError, 'goal must link a qualified, approved SVC')
    cel_id = goal.check.mismatch_id
    if cel_id is None:
        fail(NativeCheckGenerationError, 'goal requires an exact CEL check ID')
    candidate = _return_candidate(verification_set, example)
    wrapper = _WRAPPER.format(
        test_name=test_name,
        svc_id=str(goal.svc_id),
        cel_id=str(cel_id),
        module=str(target.module),
        function=str(target.function),
        input_json=json.dumps(
            mutable_json(example.value['input']),
            separators=(',', ':'),
            allow_nan=False,
        ),
        candidate_id=str(candidate.candidate_id),
        interpretation=str(candidate.interpretation),
        property_revision=int(candidate.property_revision),
        scope=str(candidate.scope),
        required_data=tuple(map(str, candidate.required_data)),
    )
    return NativeCheckPlan(
        goal=goal,
        requirement_id=verification_set.requirement_id,
        requirement_revision=verification_set.requirement_revision.revision,
        rule_scope=candidate.scope,
        required_data=candidate.required_data,
        files=MappingProxyType(
            {
                test_path.as_posix(): wrapper.encode(),
                test_path.with_suffix('.applicability.cel').as_posix(): (
                    candidate.applicability_expression.encode()
                ),
                test_path.with_suffix('.sufficiency.cel').as_posix(): (
                    candidate.sufficiency_expression.encode()
                ),
                test_path.with_suffix('.predicate.cel').as_posix(): (
                    candidate.predicate_expression.encode()
                ),
            },
        ),
    )


def _test_location(node_id: str) -> tuple[PurePosixPath, str]:
    relative_path, _, test_name = node_id.partition('::')
    if not _TEST_PATH.fullmatch(relative_path):
        fail(NativeCheckGenerationError, 'project-relative pytest file required')
    if not test_name.startswith('test_') or not _python_identifier(test_name):
        fail(NativeCheckGenerationError, 'exact pytest function node required')
    return PurePosixPath(relative_path), test_name


def _return_candidate(
    verification_set: invariant.GeneratedVerificationSet,
    example: invariant.Observation,
) -> invariant.OracleCandidate:
    candidate = verification_set.candidate
    if candidate is None or candidate.status is invariant.CandidateStatus.EXCLUDED:
        fail(NativeCheckGenerationError, 'goal requires a usable oracle candidate')
    if example.value.keys() != _RETURN_FIELDS or not _RETURN_FIELDS.issuperset(
        candidate.required_data,
    ):
        fail(NativeCheckGenerationError, 'goal requires a return observation')
    if not invariant.assess_readiness(verification_set).ready:
        fail(NativeCheckGenerationError, 'goal requires a ready verification set')
    if (
        invariant.evaluate_candidate(candidate, example).verdict
        is not invariant.Verdict.P
    ):
        fail(NativeCheckGenerationError, 'approved return example must satisfy CEL')
    return candidate
