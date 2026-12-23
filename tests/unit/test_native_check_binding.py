"""Tie external preparation evidence to every approved native verification case."""

from dataclasses import replace

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs

from invariant_clarification.atdd_preparation import (
    ExpectedCheck,
    NodeEvidence,
    NodeOutcome,
    PhaseEvidence,
    PreparationEvidence,
)
from invariant_clarification.domain.enums import Verdict
from invariant_clarification.native_preparation.check_binding import (
    NativeCaseCheck,
    NativeCheckBindingError,
    bind_native_checks,
)
from invariant_clarification.reqstool_binding import ReqstoolBinding

_CASES = ('sample:SVC_0001', 'sample:SVC_0002')
_FIRST = ExpectedCheck('tests/test_sample.py::test_duplicates', 'duplicate-dropped')
_SECOND = ExpectedCheck('tests/test_sample.py::test_unique', 'unique-dropped')


def _requirement() -> ReqstoolBinding:
    return ReqstoolBinding(
        'sample:REQ_0001',
        '1.2.0',
        'Preserve one copy of each sample value.',
        ((_CASES[0], '1.0.0'), (_CASES[1], '2.0.0')),
    )


def _evidence(*nodes: NodeEvidence) -> PreparationEvidence:
    return PreparationEvidence(
        ready=True,
        nodes=nodes,
        issues=(),
        exit_code=int(
            any(node.outcome is NodeOutcome.EXPECTED_MISMATCH for node in nodes)
        ),
        collected_node_ids=tuple(sorted(node.check.node_id for node in nodes)),
    )


def _node(check: ExpectedCheck, *, red: bool = False) -> NodeEvidence:
    return NodeEvidence(
        check=check,
        outcome=NodeOutcome.EXPECTED_MISMATCH if red else NodeOutcome.PASSED,
        phases=(
            PhaseEvidence('setup', 'passed', was_xfail=False),
            PhaseEvidence('call', 'failed' if red else 'passed', was_xfail=False),
            PhaseEvidence('teardown', 'passed', was_xfail=False),
        ),
        oracle_verdict=Verdict.F if red else Verdict.P,
        observed_mismatch_id=check.mismatch_id,
    )


class TestNativeCheckBinding:
    """Verify coverage and the exact preparation result for each case."""

    @SVCs('invariant-clarification:SVC_CORE_APP_0001.3')  # noqa: WPS226
    def test_missing_native_case_blocks(self) -> None:
        """One conclusive result cannot establish an absent required SVC."""
        with pytest.raises(
            NativeCheckBindingError, match='required native verification cases'
        ):
            bind_native_checks(
                _requirement(),
                (NativeCaseCheck(_CASES[0], _FIRST),),
                _evidence(_node(_FIRST, red=True)),
            )

    def test_bound_cases_preserve_expected_red(self) -> None:
        """Reordering must not change the SVC revision or disguise a failure."""
        bound = bind_native_checks(
            _requirement(),
            (NativeCaseCheck(_CASES[1], _SECOND), NativeCaseCheck(_CASES[0], _FIRST)),
            _evidence(_node(_SECOND), _node(_FIRST, red=True)),
        )
        assert tuple(
            (entry.svc_id, entry.svc_revision, entry.outcome) for entry in bound
        ) == (
            (_CASES[0], '1.0.0', NodeOutcome.EXPECTED_MISMATCH),
            (_CASES[1], '2.0.0', NodeOutcome.PASSED),
        )
        assert tuple(entry.node_id for entry in bound) == (
            _FIRST.node_id,
            _SECOND.node_id,
        )

    @SVCs('invariant-clarification:SVC_CORE_APP_0001.3')  # noqa: WPS226
    def test_old_manifest_cannot_cover_new_check(self) -> None:
        """The same test name with a different CEL ID is different evidence."""
        older = ExpectedCheck(_FIRST.node_id, 'old-oracle')
        with pytest.raises(
            NativeCheckBindingError, match='does not match the approved nodes'
        ):
            _bind_two(_evidence(_node(older, red=True), _node(_SECOND)))

    @pytest.mark.parametrize('red', [False, True])
    @SVCs('invariant-clarification:SVC_CORE_APP_0001.3')  # noqa: WPS226
    def test_wrong_observed_cel_id_blocks(self, *, red: bool) -> None:
        """Keep the declared ID and tamper only with the observed CEL result."""
        different = replace(_node(_FIRST, red=red), observed_mismatch_id='other-oracle')
        with pytest.raises(
            NativeCheckBindingError, match='lacks the approved CEL result'
        ):
            _bind_two(_evidence(different, _node(_SECOND)))

    @SVCs('invariant-clarification:SVC_CORE_APP_0001.3')  # noqa: WPS226
    def test_missing_teardown_cannot_be_ready(self) -> None:
        """A plain ready flag does not establish a complete test lifecycle."""
        first = _node(_FIRST)
        incomplete = replace(first, phases=first.phases[:2])
        with pytest.raises(NativeCheckBindingError, match='invalid phase evidence'):
            _bind_two(_evidence(incomplete, _node(_SECOND)))

    @SVCs('invariant-clarification:SVC_CORE_APP_0001.3')  # noqa: WPS226
    def test_wrong_pytest_exit_code_cannot_be_ready(self) -> None:
        """A report with expected red cannot claim that pytest exited cleanly."""
        observed = _evidence(_node(_FIRST, red=True), _node(_SECOND))
        report = replace(observed, exit_code=0)
        with pytest.raises(
            NativeCheckBindingError, match='does not match the node outcomes'
        ):
            _bind_two(report)


def _bind_two(report: PreparationEvidence) -> None:
    bind_native_checks(
        _requirement(),
        (NativeCaseCheck(_CASES[0], _FIRST), NativeCaseCheck(_CASES[1], _SECOND)),
        report,
    )
