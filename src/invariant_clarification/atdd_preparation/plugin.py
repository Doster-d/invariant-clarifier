"""Collect real pytest hook evidence without importing or invoking pytest."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, cast

from invariant_clarification.atdd_preparation.evidence import (
    ExpectedCheck,
    NodeEvidence,
    NodeOutcome,
    Phase,
    PhaseEvidence,
    PreparationEvidence,
    PreparationIssue,
    PreparationReason,
)
from invariant_clarification.atdd_preparation.hooks import (
    ScopedHooks,
    is_native,
    pytest_host,
)
from invariant_clarification.atdd_preparation.oracle import (
    OracleMismatch,
    OracleNotDefinite,
    OracleSignal,
)
from invariant_clarification.domain.enums import Verdict
from invariant_clarification.domain.errors import fail

if TYPE_CHECKING:
    import pytest

# Stable pytest outcome/exit-code contracts; the host supplies the pytest objects.
_TESTS_FAILED = 1
_CALL: Phase = 'call'
_PHASES = ('setup', _CALL, 'teardown')
_COLLECT_REASONS = MappingProxyType(
    {
        'failed': PreparationReason.COLLECTION_FAILED,
        'skipped': PreparationReason.COLLECTION_SKIPPED,
    }
)


def _check_ids(checks: Iterable[ExpectedCheck]) -> dict[str, ExpectedCheck]:
    by_node: dict[str, ExpectedCheck] = {}
    for check in checks:
        if check.node_id in by_node:
            fail(ValueError, 'expected pytest node IDs must be unique')
        by_node[check.node_id] = check
    if not by_node:
        fail(ValueError, 'declare at least one expected pytest node ID')
    return by_node


def _phase_reason(
    phase: PhaseEvidence,
    call_failure: PreparationReason | None,
) -> PreparationReason | None:
    if phase.was_xfail:
        return PreparationReason.XFAIL
    if phase.outcome == 'passed':
        return None
    if phase.outcome == 'skipped':
        return PreparationReason.PHASE_SKIPPED
    if phase.phase == _CALL and phase.outcome == 'failed':
        return call_failure
    return PreparationReason.PHASE_FAILED


def _run_issue(
    check: ExpectedCheck,
    phases: tuple[PhaseEvidence, ...],
    call_failure: PreparationReason | None,
) -> PreparationIssue | None:
    for phase in phases:
        reason = _phase_reason(phase, call_failure)
        if reason is not None:
            return PreparationIssue(reason, check.node_id, phase.phase)
    if tuple(report.phase for report in phases) != _PHASES:
        return PreparationIssue(PreparationReason.PHASES_INCOMPLETE, check.node_id)
    return None


def _pass_issue(check: ExpectedCheck, signal: OracleSignal) -> PreparationIssue | None:
    if check.mismatch_id is None:
        return None
    verdict, mismatch_id = signal
    reason = PreparationReason.ORACLE_NOT_OBSERVED
    if verdict is Verdict.P:
        if mismatch_id == check.mismatch_id:
            return None
        reason = PreparationReason.MISMATCH_ID_MISMATCH
    return PreparationIssue(reason, check.node_id, _CALL)


class PreparationPlugin:  # noqa: WPS214
    """Observe an explicit, single-process pytest run for declared nodes.

    Pass a fresh instance to the external host's ``pytest.main`` via ``plugins``.
    Then pass the returned exit code to ``evidence``. This does not isolate or
    attest tests. Only native ``pytest.Function`` items and standard reports are
    supported. Unittest, subtests, custom lifecycles and arbitrary third-party
    plugins are unsupported. Use a standalone host with plugin autoload disabled.
    Serialized reports do not establish the call-scoped OracleSignal.
    """

    def __init__(
        self, checks: Iterable[ExpectedCheck], *, project_root: Path | None = None
    ) -> None:
        """Validate exact node IDs and bind collection to a root when supplied."""
        self._checks = _check_ids(checks)
        self._project_root = project_root
        self._scoped = ScopedHooks(self._checks)
        self._collected: Counter[str] = Counter()
        self._xfail_nodes: set[str] = set()
        self._unsupported_nodes: set[str] = set()
        self._session_issues: list[PreparationIssue] = []
        self._phases: dict[str, list[PhaseEvidence]] = defaultdict(list)
        self._signals: dict[str, OracleMismatch | OracleNotDefinite] = {}

    def pytest_configure(self, config: pytest.Config) -> None:
        """Register call and fixture wrappers in the external pytest host."""
        self._scoped.register(config.pluginmanager)

    def pytest_collection_finish(self, session: pytest.Session) -> None:
        """Record selected node IDs and identify unsupported item types and marks."""
        ignore_xfail = session.config.getoption('runxfail')
        native_function = pytest_host().Function
        for node in session.items:
            self._collected[node.nodeid] += 1
            if self._wrong_path(node.nodeid, node.path):
                self._session_issues.append(
                    PreparationIssue(PreparationReason.WRONG_TEST_PATH, node.nodeid)
                )
            if not is_native(node, native_function):
                self._unsupported_nodes.add(node.nodeid)
            if ignore_xfail or node.get_closest_marker('xfail') is not None:
                self._xfail_nodes.add(node.nodeid)

    def pytest_collectreport(self, report: pytest.CollectReport) -> None:
        """Capture collection failures and skips without parsing diagnostics."""
        reason = _COLLECT_REASONS.get(report.outcome)
        if reason is not None:
            self._session_issues.append(PreparationIssue(reason, report.nodeid))

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        """Record the actual setup, call, or teardown outcome."""
        if not is_native(report, pytest_host().TestReport):
            self._unsupported_nodes.add(report.nodeid)
            return
        mark = getattr(report, 'wasxfail', None)
        self._phases[report.nodeid].append(
            PhaseEvidence(cast('Phase', report.when), report.outcome, mark is not None),
        )

    def pytest_sessionfinish(self, session: pytest.Session) -> None:
        """Capture marks added after collection."""
        self._xfail_nodes.update(
            node.nodeid
            for node in session.items
            if node.get_closest_marker('xfail') is not None
        )

    def pytest_exception_interact(
        self,
        call: pytest.CallInfo[object],
        report: pytest.CollectReport | pytest.TestReport,
    ) -> None:
        """Capture only the original exception of a failed call."""
        if (
            call.when != _CALL
            or call.excinfo is None
            or report.outcome != 'failed'
            or report.nodeid in self._unsupported_nodes
        ):
            return
        exception = call.excinfo.value
        if isinstance(exception, (OracleMismatch, OracleNotDefinite)):
            self._signals[report.nodeid] = exception

    def evidence(self, exit_code: int) -> PreparationEvidence:
        """Validate observed outcomes against the predeclared check manifest."""
        nodes, issues = self._assemble_nodes()
        reported = self._collected.keys() | self._phases.keys()
        reported.update(self._unsupported_nodes)
        issues.extend(
            PreparationIssue(PreparationReason.UNEXPECTED_NODE, node_id)
            for node_id in reported - self._checks.keys()
        )
        expected_exit = int(
            any(node.outcome is NodeOutcome.EXPECTED_MISMATCH for node in nodes),
        )
        if exit_code not in {0, _TESTS_FAILED} or (
            not issues and exit_code != expected_exit
        ):
            issues.append(PreparationIssue(PreparationReason.PYTEST_EXIT))
        return PreparationEvidence(
            ready=not issues,
            nodes=nodes,
            issues=tuple(
                sorted(issues, key=lambda issue: (issue.node_id or '', issue.reason)),
            ),
            exit_code=int(exit_code),
            collected_node_ids=tuple(sorted(self._collected.elements())),
        )

    def _assemble_nodes(
        self,
    ) -> tuple[tuple[NodeEvidence, ...], list[PreparationIssue]]:
        issues = self._session_issues.copy()
        nodes: list[NodeEvidence] = []
        for node_id in sorted(self._checks):
            node, issue = self._node_evidence(self._checks[node_id])
            nodes.append(node)
            if issue is not None:
                issues.append(issue)
        return tuple(nodes), issues

    def _node_evidence(
        self,
        check: ExpectedCheck,
    ) -> tuple[NodeEvidence, PreparationIssue | None]:
        phases = tuple(self._phases.get(check.node_id, ()))
        exception = self._signals.get(check.node_id)
        signal = _oracle_signal(exception)
        if exception is None:
            signal = self._scoped.passed_oracles.get(check.node_id, signal)
        issue = self._collection_issue(check.node_id) or _run_issue(
            check,
            phases,
            self._call_failure(check, exception),
        )
        if issue is None and exception is None:
            issue = _pass_issue(check, signal)
        outcome = NodeOutcome.BLOCKED
        if issue is None:
            outcome = NodeOutcome.PASSED
            if signal[0] is Verdict.F:
                outcome = NodeOutcome.EXPECTED_MISMATCH
        return NodeEvidence(check, outcome, phases, *signal), issue

    def _call_failure(
        self,
        check: ExpectedCheck,
        exception: OracleMismatch | OracleNotDefinite | None,
    ) -> PreparationReason | None:
        if isinstance(exception, OracleMismatch):
            if exception in self._scoped.fixture_failures:
                return PreparationReason.FIXTURE_FAILED
            if exception.mismatch_id == check.mismatch_id:
                return None
            return PreparationReason.MISMATCH_ID_MISMATCH
        if isinstance(exception, OracleNotDefinite):
            return PreparationReason.ORACLE_NOT_DEFINITE
        return PreparationReason.PHASE_FAILED

    def _collection_issue(self, node_id: str) -> PreparationIssue | None:
        count = self._collected[node_id]
        if count == 0:
            return PreparationIssue(PreparationReason.NOT_COLLECTED, node_id)
        if count > 1:
            return PreparationIssue(PreparationReason.DUPLICATE_NODE, node_id)
        if node_id in self._unsupported_nodes:
            return PreparationIssue(PreparationReason.UNSUPPORTED_ITEM, node_id)
        if node_id in self._xfail_nodes:
            return PreparationIssue(PreparationReason.XFAIL, node_id)
        return None

    def _wrong_path(self, node_id: str, actual: Path) -> bool:
        root = self._project_root
        if root is None or node_id not in self._checks:
            return False
        return actual != root / node_id.partition('::')[0]


def _oracle_signal(
    exception: OracleMismatch | OracleNotDefinite | None,
) -> OracleSignal:
    if isinstance(exception, OracleMismatch):
        return Verdict.F, exception.mismatch_id
    if isinstance(exception, OracleNotDefinite):
        return exception.verdict, None
    return None, None
