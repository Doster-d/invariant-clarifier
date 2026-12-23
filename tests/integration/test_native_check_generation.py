"""Exercise generated checks in external pytest against disposable implementations."""

import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs

from invariant_clarification import (
    GeneratedVerificationSet,
    Observation,
    RequirementRevision,
    assess_readiness,
    generate_verification_set,
)
from invariant_clarification.atdd_preparation import ExpectedCheck
from invariant_clarification.native_preparation.check_binding import NativeCaseCheck
from invariant_clarification.native_preparation.check_generation import (
    NativeCheckGenerationError,
    NativeCheckPlan,
    PythonReturnTarget,
    generate_native_check,
)

_REQ_ID = 'sample:REQ_POINTS'
_SVC_ID = 'sample:SVC_POINTS.1'
_NODE_ID = 'acceptance/test_points.py::test_increment'
_CEL_ID = 'points-increment-v7'
_GOAL = NativeCaseCheck(_SVC_ID, ExpectedCheck(_NODE_ID, _CEL_ID))
_TARGET = PythonReturnTarget('sample.points', 'increment')
_REVISION = 7
_RUNNER_TIMEOUT = 15
_INPUT_KEY = 'input'
_RESULT_KEY = 'result'
_LABEL = 'quote \'" and newline\nπ'
_INPUT = (('points', 2), ('label', _LABEL))
_EXAMPLE = Observation.from_value({_INPUT_KEY: dict(_INPUT), _RESULT_KEY: 3})
_TARGET_MISMATCH = """
from invariant_clarification import Evaluation, Verdict
from invariant_clarification.atdd_preparation import OracleMismatch

def fail_before_observing():
    evaluation = Evaluation(
        'target-internal-oracle', Verdict.F, applicable=True, sufficient=True,
    )
    raise OracleMismatch(evaluation, mismatch_id={cel_id!r})
"""
_RUNNER = """
import json
import sys

import pytest

from invariant_clarification.atdd_preparation import ExpectedCheck, PreparationPlugin

class NativeLink:
    def pytest_collection_finish(self, session):
        self.links = {item.nodeid: item.obj.svc_ids for item in session.items}

check = ExpectedCheck(*sys.argv[1:])
plugin = PreparationPlugin((check,))
link = NativeLink()
exit_code = pytest.main(
    ['-q', '-p', 'no:cacheprovider', '--', check.node_id],
    plugins=[link, plugin],
)
evidence = plugin.evidence(exit_code)
(node,) = evidence.nodes
assert evidence.collected_node_ids == (check.node_id,)
reported = exit_code, node.outcome, node.oracle_verdict
if evidence.ready:
    print(json.dumps((*reported, node.observed_mismatch_id, link.links[check.node_id])))
else:
    print(json.dumps((*reported, [issue.reason for issue in evidence.issues],
                      node.observed_mismatch_id)))
"""


def _verification_set(
    requirement_id: str = _REQ_ID,
    *,
    predicate_expression: str | None = ' result == input.points + 1 ',
) -> GeneratedVerificationSet:
    return generate_verification_set(
        RequirementRevision(
            requirement_id=requirement_id,
            revision=_REVISION,
            description='Return the points incremented by one.',
            scope='score calculation',
            required_data=(_INPUT_KEY, _RESULT_KEY),
            svc_ids=(_SVC_ID,),
            applicability_expression=' input.points >= 0  // π\r\n',
            sufficiency_expression='\tinput.label.endsWith("π")\n',
            predicate_expression=predicate_expression,
        ),
    )


def _install_plan(sandbox: Path, plan: NativeCheckPlan) -> None:
    for path, payload in plan.files.items():
        destination = sandbox / path
        assert destination.resolve().is_relative_to(sandbox)
        destination.parent.mkdir(exist_ok=True, parents=True)
        destination.write_bytes(payload)


def _run(sandbox: Path, implementation: str) -> object:
    package = sandbox / 'sample'
    package.mkdir()
    (package / '__init__.py').touch()
    (package / 'points.py').write_text(implementation, encoding='utf-8')
    (sandbox / 'pytest.ini').write_text('[pytest]\n', encoding='utf-8')
    env = {
        key: text
        for key, text in os.environ.items()
        if key not in {'PYTEST_ADDOPTS', 'PYTEST_PLUGINS'}
    }
    env['PYTEST_DISABLE_PLUGIN_AUTOLOAD'] = '1'
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    process = subprocess.run(  # noqa: S603
        [sys.executable, '-c', _RUNNER, _NODE_ID, _CEL_ID],
        cwd=sandbox,
        env=env,
        capture_output=True,
        check=False,
        text=True,
        timeout=_RUNNER_TIMEOUT,
    )
    assert process.returncode == 0, process.stderr or process.stdout
    return json.loads(process.stdout.splitlines()[-1])


@SVCs('invariant-clarification:SVC_CORE_APP_0001.2')
def test_external_check_preserves_input_order(tmp_path: Path) -> None:
    """Run a generated check with exact key order and escaped input literals."""
    plan = generate_native_check(_verification_set(), _GOAL, _TARGET, _EXAMPLE)
    _install_plan(tmp_path, plan)

    evidence = _run(
        tmp_path,
        'def increment(payload):\n'
        f"    assert payload['label'] == {_LABEL!r}\n"
        '    points_first = next(iter(payload)) == "points"\n'
        '    return payload["points"] + points_first\n',
    )

    assert evidence == [0, 'passed', 'P', _CEL_ID, [_SVC_ID]]


class TestCheckPlan:
    """Keep the supplied collection path and defer imports to the external runner."""

    @pytest.mark.parametrize(
        ('predicate', 'diagnostic'),
        [(None, 'MISSING_EXPRESSION'), ('result ==', 'TECHNICAL_ORACLE_ERROR')],
    )
    @SVCs(
        'invariant-clarification:SVC_CORE_APP_0001',
        'invariant-clarification:SVC_CORE_APP_0001.3',  # noqa: WPS226
    )
    def test_unready_blocks_native_check(
        self, predicate: str | None, diagnostic: str
    ) -> None:
        """Block executable checks for incomplete and technically invalid sets."""
        verification_set = _verification_set(predicate_expression=predicate)
        readiness = assess_readiness(verification_set)

        assert not readiness.ready
        assert diagnostic in {entry.code for entry in readiness.diagnostics}
        with pytest.raises(NativeCheckGenerationError):
            generate_native_check(verification_set, _GOAL, _TARGET, _EXAMPLE)

    def test_generation_does_not_import_target(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Only the external wrapper may import the project's target."""
        (tmp_path / 'generation_probe.py').write_text(
            'from pathlib import Path\n'
            'Path(__file__).with_suffix(".imported").touch()\n'
            'def probe(payload):\n    return payload["points"] + 1\n',
            encoding='utf-8',
        )
        monkeypatch.syspath_prepend(str(tmp_path))
        target = PythonReturnTarget('generation_probe', 'probe')

        generate_native_check(_verification_set(), _GOAL, target, _EXAMPLE)

        assert not (tmp_path / 'generation_probe.imported').exists()

    @SVCs('invariant-clarification:SVC_CORE_APP_0001.3')  # noqa: WPS226
    def test_missing_candidate_cannot_emit_check(self) -> None:
        """A valid example alone does not supply an executable interpretation."""
        draft = replace(_verification_set(), candidate=None)
        with pytest.raises(NativeCheckGenerationError, match='usable oracle candidate'):
            generate_native_check(draft, _GOAL, _TARGET, _EXAMPLE)

    @pytest.mark.parametrize('stem', ['points_test', 'api-v2/pkg.1/test_points'])
    def test_cel_files_follow_collection_path(self, stem: str) -> None:
        """Both pytest naming conventions keep sibling expressions beside the file."""
        node_id = f'{stem}.py::test_increment'
        goal = replace(_GOAL, check=ExpectedCheck(node_id, _CEL_ID))
        plan = generate_native_check(_verification_set(), goal, _TARGET, _EXAMPLE)
        assert plan.files.keys() == {
            f'{stem}.py',
            f'{stem}.applicability.cel',
            f'{stem}.sufficiency.cel',
            f'{stem}.predicate.cel',
        }

    @pytest.mark.parametrize(
        'filename',
        [
            '/test_points.py',
            'api//test_points.py',
            'api/./test_points.py',
            'api/../test_points.py',
            'api/.hidden/test_points.py',
            'api/points.py',
        ],
    )
    def test_rejects_noncanonical_file(self, filename: str) -> None:
        """Do not alias a different collection node by normalizing its path."""
        check = ExpectedCheck(f'{filename}::test_increment', _CEL_ID)
        with pytest.raises(NativeCheckGenerationError, match='project-relative'):
            generate_native_check(
                _verification_set(), replace(_GOAL, check=check), _TARGET, _EXAMPLE
            )


@pytest.mark.parametrize(
    'target_behavior',
    [
        'fail_before_observing()\n',
        'def increment(payload):\n    fail_before_observing()\n',
        pytest.param(
            'class LazyResult(list):\n'
            '    def __iter__(self):\n'
            '        yield fail_before_observing()\n'
            'def increment(payload):\n'
            '    return LazyResult()\n',
            id='lazy-return',
        ),
    ],
)
@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')  # noqa: WPS226
def test_target_mismatch_is_technical_failure(
    tmp_path: Path, target_behavior: str
) -> None:
    """Target import, call and return materialization cannot supply CEL evidence."""
    plan = generate_native_check(_verification_set(), _GOAL, _TARGET, _EXAMPLE)
    _install_plan(tmp_path, plan)

    evidence = _run(tmp_path, _TARGET_MISMATCH.format(cel_id=_CEL_ID) + target_behavior)

    assert evidence == [1, 'blocked', None, ['phase_failed'], None]


class TestNativeCheckGeneration:
    """Verify native CEL plans and reject unsupported generation inputs."""

    @SVCs(
        'invariant-clarification:SVC_CORE_APP_0001',
        'invariant-clarification:SVC_CORE_APP_0001.2',
    )
    def test_external_semantic_red_then_green(self, tmp_path: Path) -> None:
        """Execute the same ready set against matching and mismatching targets."""
        verification_set = _verification_set()
        property_model = verification_set.property
        assert property_model is not None
        assert (property_model.property_id, property_model.revision) == (
            f'{_REQ_ID}:property',
            _REVISION,
        )
        assert assess_readiness(verification_set).ready

        plan = generate_native_check(verification_set, _GOAL, _TARGET, _EXAMPLE)
        red_target = tmp_path / 'red'
        green_target = tmp_path / 'green'
        _install_plan(red_target, plan)
        _install_plan(green_target, plan)

        assert _run(
            red_target,
            'def increment(payload):\n    return payload.pop("points")\n',
        ) == [1, 'expected_mismatch', 'F', _CEL_ID, [_SVC_ID]]
        assert _run(
            green_target,
            'def increment(payload):\n    return payload.pop("points") + 1\n',
        ) == [0, 'passed', 'P', _CEL_ID, [_SVC_ID]]

    @pytest.mark.parametrize(
        ('kind', 'expected'),
        [
            ('applicability', [1, 'blocked', 'NA', ['oracle_not_definite'], None]),
            ('sufficiency', [1, 'blocked', 'U', ['oracle_not_definite'], None]),
            ('predicate', [1, 'expected_mismatch', 'F', _CEL_ID, [_SVC_ID]]),
        ],
    )
    @SVCs('invariant-clarification:SVC_CORE_APP_0001.2')
    def test_external_wrapper_reads_sibling_cel(
        self, tmp_path: Path, kind: str, expected: list[object]
    ) -> None:
        """A project-side CEL change cannot be hidden behind inlined expressions."""
        plan = generate_native_check(_verification_set(), _GOAL, _TARGET, _EXAMPLE)
        _install_plan(tmp_path, plan)
        (tmp_path / 'acceptance' / f'test_points.{kind}.cel').write_bytes(b'false')

        evidence = _run(
            tmp_path,
            'def increment(payload):\n    return payload.pop("points") + 1\n',
        )

        assert evidence == expected

    @SVCs('invariant-clarification:SVC_CORE_APP_0001.1')
    def test_preserves_named_cel_bytes(self) -> None:
        """Repeated approved input produces the same files without rewriting CEL."""
        verification_set = _verification_set()
        plan = generate_native_check(verification_set, _GOAL, _TARGET, _EXAMPLE)

        assert (plan.goal, plan.requirement_revision) == (_GOAL, _REVISION)
        assert plan.files.keys() == {
            'acceptance/test_points.py',
            'acceptance/test_points.applicability.cel',
            'acceptance/test_points.sufficiency.cel',
            'acceptance/test_points.predicate.cel',
        }
        assert {
            path: payload
            for path, payload in plan.files.items()
            if path.endswith('.cel')
        } == {
            'acceptance/test_points.applicability.cel': (
                ' input.points >= 0  // π\r\n'.encode()
            ),
            'acceptance/test_points.sufficiency.cel': (
                '\tinput.label.endsWith("π")\n'.encode()
            ),
            'acceptance/test_points.predicate.cel': b' result == input.points + 1 ',
        }

        repeated_example = Observation.from_value(
            {_RESULT_KEY: 3, _INPUT_KEY: dict(_INPUT)},
        )

        assert (
            generate_native_check(verification_set, _GOAL, _TARGET, repeated_example)
            == plan
        )

    @SVCs('invariant-clarification:SVC_CORE_APP_0001.3')  # noqa: WPS226
    def test_rejects_candidate_revision_mismatch(self) -> None:
        """A structurally valid CEL predicate cannot replace the approved one."""
        verification_set = _verification_set()
        different = replace(
            verification_set,
            requirement_revision=replace(
                verification_set.requirement_revision,
                predicate_expression='true',
            ),
        )

        with pytest.raises(NativeCheckGenerationError, match='ready verification set'):
            generate_native_check(different, _GOAL, _TARGET, _EXAMPLE)

    @pytest.mark.parametrize(
        ('goal', 'requirement_id', 'error'),
        [
            (_GOAL, 'REQ_POINTS', 'qualified requirement ID'),
            (
                replace(_GOAL, svc_id='sample:SVC_other'),
                _REQ_ID,
                'qualified, approved SVC',
            ),
            (
                replace(_GOAL, check=ExpectedCheck(_NODE_ID)),
                _REQ_ID,
                'exact CEL check ID',
            ),
            (
                replace(
                    _GOAL, check=ExpectedCheck('../test_points.py::test_case', _CEL_ID)
                ),
                _REQ_ID,
                'project-relative pytest file',
            ),
            (
                replace(
                    _GOAL, check=ExpectedCheck('test_points.py::test_case[1]', _CEL_ID)
                ),
                _REQ_ID,
                'exact pytest function node',
            ),
        ],
    )
    @SVCs('invariant-clarification:SVC_CORE_APP_0001.3')  # noqa: WPS226
    def test_rejects_unbound_or_unsafe_goal(
        self, goal: NativeCaseCheck, requirement_id: str, error: str
    ) -> None:
        """A check needs qualified links, an exact function node and a CEL ID."""
        with pytest.raises(NativeCheckGenerationError, match=error):
            generate_native_check(
                _verification_set(requirement_id), goal, _TARGET, _EXAMPLE
            )

    @pytest.mark.parametrize(
        ('module', 'function'),
        [
            ('sample..points', 'increment'),
            ('sample.class', 'increment'),
            ('sample.points', 'increment(payload)'),
            ('sample.points', 'class'),
        ],
    )
    def test_rejects_non_identifier_target(self, module: str, function: str) -> None:
        """Neither part of a target is a Python source fragment."""
        with pytest.raises(NativeCheckGenerationError):
            PythonReturnTarget(module, function)

    @pytest.mark.parametrize(
        'example',
        [
            {_INPUT_KEY: dict(_INPUT), 'exception': 'ValueError'},
            {_INPUT_KEY: dict(_INPUT), _RESULT_KEY: 3, 'exception': 'ValueError'},
            {_INPUT_KEY: dict(_INPUT), _RESULT_KEY: 2},
            {_INPUT_KEY: dict(_INPUT, points=-1), _RESULT_KEY: 0},
            {_INPUT_KEY: dict(_INPUT, label='other'), _RESULT_KEY: 3},
        ],
    )
    @SVCs('invariant-clarification:SVC_CORE_APP_0001.3')  # noqa: WPS226
    def test_rejects_unsuitable_example(self, example: dict[str, object]) -> None:
        """Exception, semantic F, NA and U are not passing return examples."""
        with pytest.raises(NativeCheckGenerationError):
            generate_native_check(
                _verification_set(), _GOAL, _TARGET, Observation.from_value(example)
            )
