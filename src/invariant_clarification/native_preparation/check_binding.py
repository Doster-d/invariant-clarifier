"""Join trusted external preparation reports to required native verification cases."""

from collections.abc import Sequence
from dataclasses import dataclass
from types import MappingProxyType

from invariant_clarification.atdd_preparation import (
    ExpectedCheck,
    NodeEvidence,
    NodeOutcome,
    PhaseEvidence,
    PreparationEvidence,
)
from invariant_clarification.domain.enums import Verdict
from invariant_clarification.domain.errors import fail
from invariant_clarification.reqstool_binding import ReqstoolBinding

_SETUP = PhaseEvidence('setup', 'passed', was_xfail=False)
_TEARDOWN = PhaseEvidence('teardown', 'passed', was_xfail=False)
_EXPECTED_OBSERVATIONS = MappingProxyType(
    {
        NodeOutcome.PASSED: (
            Verdict.P,
            (_SETUP, PhaseEvidence('call', 'passed', was_xfail=False), _TEARDOWN),
        ),
        NodeOutcome.EXPECTED_MISMATCH: (
            Verdict.F,
            (_SETUP, PhaseEvidence('call', 'failed', was_xfail=False), _TEARDOWN),
        ),
    }
)


class NativeCheckBindingError(ValueError):
    """The preparation report does not cover the approved native checks."""


@dataclass(frozen=True, slots=True)
class NativeCaseCheck:
    """Bind one exact pytest node to an approved verification case."""

    svc_id: str
    check: ExpectedCheck


@dataclass(frozen=True, slots=True)
class NativeCaseResult:
    """One native case revision with its prepared pytest node outcome."""

    svc_id: str
    svc_revision: str
    node_id: str
    outcome: NodeOutcome


def bind_native_checks(
    requirement: ReqstoolBinding,
    approved: Sequence[NativeCaseCheck],
    run: PreparationEvidence,
) -> tuple[NativeCaseResult, ...]:
    """Require exact coverage from a trusted native registry and pytest runner.

    The caller owns approval and binds these records to the evaluated file
    contents. Successful binding establishes preparation, not authorization.
    """
    revisions = dict(requirement.svc_revisions)
    if not revisions or {entry.svc_id for entry in approved} != revisions.keys():
        fail(
            NativeCheckBindingError,
            'coverage must match required native verification cases',
        )
    observed = _match_checked_nodes(approved, run)
    bound: list[NativeCaseResult] = []
    for entry in sorted(approved, key=_case_order):
        node = observed[entry.check.node_id]
        _require_oracle_result(node)
        bound.append(
            NativeCaseResult(
                entry.svc_id,
                revisions[entry.svc_id],
                entry.check.node_id,
                node.outcome,
            ),
        )
    return tuple(bound)


def _case_order(entry: NativeCaseCheck) -> tuple[str, str]:
    return entry.svc_id, entry.check.node_id


def _match_checked_nodes(
    approved: Sequence[NativeCaseCheck], run: PreparationEvidence
) -> dict[str, NodeEvidence]:
    if not run.ready or run.issues:
        fail(NativeCheckBindingError, 'pytest preparation is blocked')
    exits_with_failure = any(
        node.outcome is NodeOutcome.EXPECTED_MISMATCH for node in run.nodes
    )
    if run.exit_code != int(exits_with_failure):
        fail(
            NativeCheckBindingError,
            'pytest exit code does not match the node outcomes',
        )
    expected = {entry.check.node_id: entry.check for entry in approved}
    observed = {node.check.node_id: node for node in run.nodes}
    if (
        len(expected) != len(approved)
        or len(observed) != len(run.nodes)
        or tuple(sorted(expected)) != tuple(sorted(run.collected_node_ids))
        or expected != {node_id: node.check for node_id, node in observed.items()}
    ):
        fail(
            NativeCheckBindingError, 'pytest evidence does not match the approved nodes'
        )
    return observed


def _require_oracle_result(node: NodeEvidence) -> None:
    if not isinstance(node.outcome, NodeOutcome):
        fail(NativeCheckBindingError, 'pytest node has an invalid outcome')
    expected = _EXPECTED_OBSERVATIONS.get(node.outcome)
    if (
        expected is None
        or node.oracle_verdict is not expected[0]
        or node.check.mismatch_id is None
        or node.observed_mismatch_id != node.check.mismatch_id
    ):
        fail(NativeCheckBindingError, 'pytest evidence lacks the approved CEL result')
    if node.phases != expected[1]:
        fail(NativeCheckBindingError, 'pytest node has invalid phase evidence')
