# flake8: noqa: WPS202
"""Typed preparation declarations and run evidence."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from invariant_clarification.domain.enums import Verdict
from invariant_clarification.domain.errors import fail

type Phase = Literal['setup', 'call', 'teardown']


def require_identifier(identifier: str, field: str) -> None:
    """Reject empty identifiers without altering valid identifiers."""
    if not isinstance(identifier, str) or not identifier.strip():
        fail(ValueError, f'{field} must be a non-empty string')


@dataclass(frozen=True, slots=True)
class ExpectedCheck:
    """Declare an exact pytest node and its optional required CEL check ID."""

    node_id: str
    mismatch_id: str | None = None

    def __post_init__(self) -> None:
        """Validate declaration identifiers."""
        require_identifier(self.node_id, 'node_id')
        if self.mismatch_id is not None:
            require_identifier(self.mismatch_id, 'mismatch_id')


class PreparationReason(StrEnum):
    """Machine-readable reasons a run cannot establish readiness."""

    COLLECTION_FAILED = 'collection_failed'
    COLLECTION_SKIPPED = 'collection_skipped'
    NOT_COLLECTED = 'not_collected'
    DUPLICATE_NODE = 'duplicate_node'
    UNEXPECTED_NODE = 'unexpected_node'
    WRONG_TEST_PATH = 'wrong_test_path'
    UNSUPPORTED_ITEM = 'unsupported_item'
    FIXTURE_FAILED = 'fixture_failed'
    PHASES_INCOMPLETE = 'phases_incomplete'
    PHASE_FAILED = 'phase_failed'
    PHASE_SKIPPED = 'phase_skipped'
    XFAIL = 'xfail'
    ORACLE_NOT_OBSERVED = 'oracle_not_observed'
    ORACLE_NOT_DEFINITE = 'oracle_not_definite'
    MISMATCH_ID_MISMATCH = 'mismatch_id_mismatch'
    PYTEST_EXIT = 'pytest_exit'


class NodeOutcome(StrEnum):
    """A check's disposition independently of the suite exit code."""

    PASSED = 'passed'
    EXPECTED_MISMATCH = 'expected_mismatch'
    BLOCKED = 'blocked'


@dataclass(frozen=True, slots=True)
class PreparationIssue:
    """A blocker, with a pytest node and phase when available."""

    reason: PreparationReason
    node_id: str | None = None
    phase: Phase | None = None


@dataclass(frozen=True, slots=True)
class PhaseEvidence:
    """The hook-reported outcome of one test phase."""

    phase: Phase
    outcome: str
    was_xfail: bool


@dataclass(frozen=True, slots=True)
class NodeEvidence:
    """The disposition and observed reports for one declared check."""

    check: ExpectedCheck
    outcome: NodeOutcome
    phases: tuple[PhaseEvidence, ...]
    oracle_verdict: Verdict | None
    observed_mismatch_id: str | None


@dataclass(frozen=True, slots=True)
class PreparationEvidence:
    """Validated preparation evidence for one external pytest invocation."""

    ready: bool
    nodes: tuple[NodeEvidence, ...]
    issues: tuple[PreparationIssue, ...]
    exit_code: int
    collected_node_ids: tuple[str, ...]
