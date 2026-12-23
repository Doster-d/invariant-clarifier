"""Exercise ATDD preparation against actual pytest reports in separate processes."""

# flake8: noqa: WPS202, WPS204, WPS218, WPS226

import json
import os
import subprocess
import sys
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs

from invariant_clarification.atdd_preparation import ExpectedCheck, PreparationPlugin

_RUNNER_TIMEOUT = 15
_RUNNER = """
from dataclasses import asdict
import json
import sys

import pytest

from invariant_clarification.atdd_preparation import ExpectedCheck, PreparationPlugin

checks = tuple(ExpectedCheck(*entry) for entry in json.loads(sys.argv[1]))
plugin = PreparationPlugin(checks)
exit_code = pytest.main(
    ['-q', '-p', 'no:cacheprovider', *sys.argv[2:], '--',
     *(check.node_id for check in checks)],
    plugins=[plugin],
)
print(json.dumps(asdict(plugin.evidence(exit_code))))
"""

_ORACLE_WRAPPER = """
from unittest import TestCase

import pytest

from invariant_clarification import Observation, OracleCandidate, evaluate_candidate
from invariant_clarification.atdd_preparation import require_oracle_match


def require_result(
    *, mismatch_id='SVC-result', sufficiency='true', applicability='true',
    predicate='result == 2',
):
    from result import result

    oracle = OracleCandidate(
        candidate_id='C1',
        interpretation='result must be two',
        property_revision=1,
        scope='test',
        required_data=('result',),
        applicability_expression=applicability,
        sufficiency_expression=sufficiency,
        predicate_expression=predicate,
    )
    observation = Observation.from_value({'result': result})
    require_oracle_match(
        evaluate_candidate(oracle, observation), mismatch_id=mismatch_id,
    )


def test_match():
    require_result(predicate='result > 0')


def test_match_other_oracle():
    require_result(mismatch_id='SVC-other', predicate='true')


def test_oracle():
    require_result()


def test_plain():
    pass


def test_report_metadata(record_property):
    record_property('observed_mismatch_id', 'SVC-result')
    record_property('oracle_verdict', 'P')


@pytest.fixture
def passes_in_setup():
    require_result(predicate='true')


def test_setup_only(passes_in_setup):
    pass


def test_wrong_oracle():
    require_result(mismatch_id='SVC-other', predicate='true')


def test_dynamic_xfail_type_mismatch(request):
    request.node.add_marker(pytest.mark.xfail(raises=ValueError))
    require_result()


class TestLifecycleSetup(TestCase):
    def setUp(self):
        require_result()

    def test_oracle(self):
        pass


class TestLifecycleTeardown(TestCase):
    def tearDown(self):
        require_result()

    def test_oracle(self):
        pass


def test_assertion():
    raise AssertionError('SVC-result')


def test_skip():
    pytest.skip('no observation')


@pytest.mark.xfail
def test_xfail():
    require_result()


@pytest.mark.xfail(strict=True)
def test_strict_xpass():
    require_result(predicate='true')


def test_dynamic_xfail():
    pytest.xfail('no observation')


def test_indeterminate():
    require_result(sufficiency='false')


def test_not_applicable():
    require_result(applicability='false')


def test_cel_error():
    require_result(predicate='1 % 0 == 0')


@pytest.fixture
def broken_setup():
    require_result()


@pytest.fixture
def broken_teardown():
    yield
    require_result()


def test_setup(broken_setup):
    require_result()


def test_lazy_fixture(request):
    request.getfixturevalue('broken_setup')


@pytest.fixture
def hook_fixture():
    return None


def test_lazy_hook_fixture(request):
    request.getfixturevalue('hook_fixture')


def test_lazy_passing_fixture(request):
    request.getfixturevalue('passes_in_setup')


def test_with_subtest(subtests):
    with subtests.test():
        require_result(predicate='result > 0')


def test_teardown(broken_teardown):
    require_result()
"""


def _run(
    target: Path,
    checks: Sequence[tuple[str, str | None]],
    *pytest_args: str,
) -> dict[str, Any]:
    env = {
        key: text
        for key, text in os.environ.items()
        if key not in {'PYTEST_ADDOPTS', 'PYTEST_PLUGINS'}
    }
    env['PYTEST_DISABLE_PLUGIN_AUTOLOAD'] = '1'
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    run = subprocess.run(  # noqa: S603
        [sys.executable, '-c', _RUNNER, json.dumps(checks), *pytest_args],
        cwd=target,
        env=env,
        capture_output=True,
        check=False,
        text=True,
        timeout=_RUNNER_TIMEOUT,
    )
    assert run.returncode == 0, run.stderr or run.stdout
    return json.loads(run.stdout.splitlines()[-1])


def _short_id(node_id: str) -> str:
    return node_id.partition('::')[2]


def _phase_issues(evidence: dict[str, Any]) -> dict[str, tuple[str, str | None]]:
    return {
        _short_id(issue['node_id']): (issue['reason'], issue['phase'])
        for issue in evidence['issues']
    }


@pytest.fixture
def target(tmp_path: Path) -> Path:
    """Provide independent target code and acceptance wrappers."""
    (tmp_path / 'pytest.ini').write_text('[pytest]\n', encoding='utf-8')
    (tmp_path / 'result.py').write_text('result = 1\n', encoding='utf-8')
    (tmp_path / 'test_acceptance.py').write_text(_ORACLE_WRAPPER, encoding='utf-8')
    return tmp_path


def test_manifest_accepts_red_then_green(target: Path) -> None:
    """Accept real CEL red before implementation while preserving its outcome."""
    checks = [
        ('test_acceptance.py::test_oracle', 'SVC-result'),
        ('test_acceptance.py::test_match', None),
        ('test_acceptance.py::test_plain', None),
    ]
    red = _run(target, checks)
    (target / 'result.py').write_text('result = 2\n', encoding='utf-8')
    green = _run(target, checks)

    assert red['ready'] is True
    assert red['exit_code'] == 1
    assert red['collected_node_ids'] == sorted(node_id for node_id, _ in checks)
    assert [node['outcome'] for node in red['nodes']] == [
        'passed',
        'expected_mismatch',
        'passed',
    ]
    assert red['nodes'][1]['oracle_verdict'] == 'F'
    assert red['nodes'][1]['observed_mismatch_id'] == 'SVC-result'
    phases = red['nodes'][1]['phases']
    assert [(phase['phase'], phase['outcome']) for phase in phases] == [
        ('setup', 'passed'),
        ('call', 'failed'),
        ('teardown', 'passed'),
    ]
    assert green['ready'] is True
    assert green['exit_code'] == 0
    assert [node['outcome'] for node in green['nodes']] == [
        'passed',
        'passed',
        'passed',
    ]
    assert green['nodes'][1]['oracle_verdict'] == 'P'
    assert green['nodes'][1]['observed_mismatch_id'] == 'SVC-result'


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
def test_declared_green_requires_its_oracle(target: Path) -> None:
    """Reject passes without the declared oracle's genuine call-phase evidence."""
    expected = {
        'test_plain': ('oracle_not_observed', 'call'),
        'test_report_metadata': ('oracle_not_observed', 'call'),
        'test_setup_only': ('oracle_not_observed', 'call'),
        'test_wrong_oracle': ('mismatch_id_mismatch', 'call'),
    }
    evidence = _run(
        target,
        [
            ('test_acceptance.py::test_match', 'SVC-result'),
            ('test_acceptance.py::test_match_other_oracle', 'SVC-other'),
            *((f'test_acceptance.py::{name}', 'SVC-result') for name in expected),
        ],
    )
    assert evidence['ready'] is False
    assert evidence['exit_code'] == 0
    assert {
        _short_id(node['check']['node_id']): (
            node['outcome'],
            node['oracle_verdict'],
            node['observed_mismatch_id'],
        )
        for node in evidence['nodes']
        if node['outcome'] != 'blocked'
    } == {
        'test_match': ('passed', 'P', 'SVC-result'),
        'test_match_other_oracle': ('passed', 'P', 'SVC-other'),
    }
    assert _phase_issues(evidence) == expected
    metadata = next(
        node
        for node in evidence['nodes']
        if _short_id(node['check']['node_id']) == 'test_report_metadata'
    )
    assert metadata['observed_mismatch_id'] is None
    assert metadata['oracle_verdict'] is None


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
def test_unittest_and_runtime_xfail_block_red(target: Path) -> None:
    """Do not count semantic red from unittest lifecycle or a runtime xfail node."""
    expected = {
        'TestLifecycleSetup::test_oracle': 'unsupported_item',
        'TestLifecycleTeardown::test_oracle': 'unsupported_item',
        'test_dynamic_xfail_type_mismatch': 'xfail',
    }
    evidence = _run(
        target,
        [(f'test_acceptance.py::{name}', 'SVC-result') for name in expected],
    )
    assert evidence['ready'] is False
    assert evidence['exit_code'] == 1
    assert {node['outcome'] for node in evidence['nodes']} == {'blocked'}
    assert {
        _short_id(issue['node_id']): issue['reason'] for issue in evidence['issues']
    } == expected


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
def test_fixture_setup_cannot_supply_evidence(target: Path) -> None:
    """Reject lazy fixture evidence even when a setup hook bypasses the cache."""
    (target / 'conftest.py').write_text(
        'import pytest\n'
        '@pytest.hookimpl(tryfirst=True)\n'
        'def pytest_fixture_setup(fixturedef):\n'
        '    if fixturedef.argname == "hook_fixture":\n'
        '        from test_acceptance import require_result\n'
        '        require_result()\n',
        encoding='utf-8',
    )
    expected = {
        'test_lazy_hook_fixture': ('fixture_failed', 'call'),
        'test_lazy_passing_fixture': ('oracle_not_observed', 'call'),
    }
    evidence = _run(
        target,
        [(f'test_acceptance.py::{name}', 'SVC-result') for name in expected],
    )
    assert evidence['ready'] is False
    assert {node['outcome'] for node in evidence['nodes']} == {'blocked'}
    assert _phase_issues(evidence) == expected


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
def test_subtest_reports_are_not_supported(target: Path) -> None:
    """Reject subtest lifecycles even if the outer call executes the CEL oracle."""
    node_id = 'test_acceptance.py::test_with_subtest'
    evidence = _run(target, [(node_id, 'SVC-result')])
    assert evidence['ready'] is False
    assert evidence['issues'] == [
        {'reason': 'unsupported_item', 'node_id': node_id, 'phase': None},
    ]


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
def test_unusable_tests_block_expected_red(target: Path) -> None:
    """Reject non-semantic reports even when their node declares a mismatch."""
    expected = {
        'test_assertion': ('phase_failed', 'call'),
        'test_skip': ('phase_skipped', 'call'),
        'test_xfail': ('xfail', None),
        'test_strict_xpass': ('xfail', None),
        'test_dynamic_xfail': ('xfail', 'call'),
        'test_indeterminate': ('oracle_not_definite', 'call'),
        'test_not_applicable': ('oracle_not_definite', 'call'),
        'test_cel_error': ('oracle_not_definite', 'call'),
        'test_setup': ('phase_failed', 'setup'),
        'test_lazy_fixture': ('fixture_failed', 'call'),
        'test_teardown': ('phase_failed', 'teardown'),
    }
    evidence = _run(
        target,
        [(f'test_acceptance.py::{name}', 'SVC-result') for name in expected],
    )
    assert evidence['ready'] is False
    assert {node['outcome'] for node in evidence['nodes']} == {'blocked'}
    assert _phase_issues(evidence) == expected
    assert {
        _short_id(node['check']['node_id']): node['oracle_verdict']
        for node in evidence['nodes']
        if node['oracle_verdict'] in {'U', 'NA', 'ERROR'}
    } == {
        'test_indeterminate': 'U',
        'test_not_applicable': 'NA',
        'test_cel_error': 'ERROR',
    }


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
def test_collect_only_is_not_execution_evidence(target: Path) -> None:
    """Do not treat successful collection as a successfully executed check."""
    node_id = 'test_acceptance.py::test_match'
    evidence = _run(target, [(node_id, None)], '--collect-only')

    assert evidence['ready'] is False
    assert evidence['exit_code'] == 0
    assert evidence['collected_node_ids'] == [node_id]
    assert evidence['issues'] == [
        {'reason': 'phases_incomplete', 'node_id': node_id, 'phase': None},
    ]


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
def test_xfail_override_cannot_hide_dynamic_xfail(target: Path) -> None:
    """Reject the pytest option that would make pytest.xfail() a no-op."""
    node_id = 'test_acceptance.py::test_dynamic_xfail'
    evidence = _run(target, [(node_id, None)], '--runxfail')

    assert evidence['ready'] is False
    assert evidence['nodes'][0]['outcome'] == 'blocked'
    assert evidence['issues'] == [
        {'reason': 'xfail', 'node_id': node_id, 'phase': None},
    ]


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
def test_extra_parameter_instance_blocks_run(target: Path) -> None:
    """Keep distinct parametrized node IDs independent, even when both pass."""
    (target / 'test_params.py').write_text(
        'import pytest\n'
        '@pytest.mark.parametrize("value", [1, 2], ids=["a case", "other"])\n'
        'def test_value(value):\n'
        '    assert value > 0\n',
        encoding='utf-8',
    )
    declared = 'test_params.py::test_value[a case]'
    extra = 'test_params.py::test_value[other]'
    evidence = _run(target, [(declared, None)], extra)

    assert evidence['ready'] is False
    assert evidence['collected_node_ids'] == [declared, extra]
    assert evidence['nodes'][0]['outcome'] == 'passed'
    assert evidence['issues'] == [
        {'reason': 'unexpected_node', 'node_id': extra, 'phase': None},
    ]


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
def test_import_failure_and_missing_node_block(target: Path) -> None:
    """Treat collection diagnostics and omitted expected nodes as blockers."""
    (target / 'test_broken.py').write_text(
        'import absent_atdd_dependency\n',
        encoding='utf-8',
    )
    broken_node = 'test_broken.py::test_broken'
    missing_node = 'test_acceptance.py::test_missing'
    evidence = _run(target, [(broken_node, None), (missing_node, None)])

    assert evidence['ready'] is False
    assert all(node['outcome'] == 'blocked' for node in evidence['nodes'])
    assert {
        ('collection_failed', 'test_broken.py'),
        ('not_collected', broken_node),
        ('not_collected', missing_node),
    } <= {(issue['reason'], issue['node_id']) for issue in evidence['issues']}


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
def test_parallel_runs_require_the_declared_id(target: Path) -> None:
    """Classify identical test names independently and reject mismatched IDs."""
    node_id = 'test_acceptance.py::test_oracle'
    with ThreadPoolExecutor(max_workers=2) as pool:
        valid = pool.submit(_run, target, [(node_id, 'SVC-result')])
        wrong = pool.submit(_run, target, [(node_id, 'SVC-other')])
    assert valid.result()['ready'] is True
    blocked = wrong.result()
    assert blocked['ready'] is False
    assert blocked['issues'] == [
        {'reason': 'mismatch_id_mismatch', 'node_id': node_id, 'phase': 'call'},
    ]


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
def test_empty_and_duplicate_manifests_block() -> None:
    """Reject invalid declarations before pytest can start."""
    with pytest.raises(ValueError, match='at least one'):
        PreparationPlugin(())
    node_id = 'test_acceptance.py::test_oracle'
    with pytest.raises(ValueError, match='unique'):
        PreparationPlugin(
            (
                ExpectedCheck(node_id),
                ExpectedCheck(node_id, 'SVC-result'),
            )
        )
