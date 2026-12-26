"""Preparation and reproduction records; no test commands are executed here."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Literal

from pydantic import Field, PositiveInt

from invariant_clarification_experiments.task import _contracts
from invariant_clarification_experiments.task._manifest import unique_index
from invariant_clarification_experiments.task._references import EVIDENCE_DIR, SOURCES
from invariant_clarification_experiments.task._serialization import fail

if TYPE_CHECKING:
    from collections.abc import Mapping

    from invariant_clarification_experiments.task._manifest import Manifest
    from invariant_clarification_experiments.task._references import RequirementUnits

REPRODUCTION = 'harbor/tests/reproduction.yaml'
_SUCCESS = 'pass'
_TEST_FAILURE = 'test-failure'
_SIGNAL_EXIT_FLOOR = 128

CheckKind = Literal[
    'validate',
    'access',
    'baseline_control',
    'fixed_control',
    'baseline_target',
    'fixed_target',
    'other',
]
CheckOutcome = Literal['pass', 'test-failure', 'error']

_READY_OUTCOMES: tuple[tuple[CheckKind, CheckOutcome], ...] = (
    ('validate', _SUCCESS),
    ('access', _SUCCESS),
    ('baseline_control', _SUCCESS),
    ('fixed_control', _SUCCESS),
    ('baseline_target', _TEST_FAILURE),
    ('fixed_target', _SUCCESS),
)


class PreparationCheck(_contracts.ClosedModel):
    """One recorded check and its retained evidence."""

    kind: CheckKind
    command: _contracts.Argv
    exit_code: int
    outcome: CheckOutcome
    evidence_ref: _contracts.PathRef


class Preparation(_contracts.TaskDocument):
    """Selection and preparation record separate from execution."""

    status: Literal['draft', 'prepared', 'blocked', 'ready']
    selection_reason: _contracts.Text
    ambiguity: _contracts.Text | None
    risks: list[_contracts.Text]
    evidence_refs: list[_contracts.PathRef]
    checks: list[PreparationCheck]
    effort_minutes: Annotated[int, Field(ge=0)]
    responsible: _contracts.Text
    recorded_on: _contracts.IsoDate
    open_questions: list[_contracts.Text]


class Revision(_contracts.ClosedModel):
    """Pinned test environment for one source revision."""

    revision: _contracts.Text
    image: _contracts.ImageRef
    dependencies_ref: _contracts.PathRef
    commands: Annotated[list[_contracts.Argv], Field(min_length=1)]


class Limits(_contracts.ClosedModel):
    """Hard limits recorded for reproduction; networking is prohibited."""

    cpu: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    memory_mb: PositiveInt
    timeout_seconds: PositiveInt
    network: _contracts.NetworkDisabled


class Reproduction(_contracts.TaskDocument):
    """Recorded two-revision recipe; the metadata reader never executes it."""

    baseline: Revision
    fixed: Revision
    control_tests: Annotated[list[_contracts.Text], Field(min_length=1)]
    target_test: _contracts.Text
    limits: Limits


class PreparationChecks:
    """Check recorded evidence and recipes without asserting actual readiness."""

    def __init__(self, manifest: Manifest) -> None:
        self._manifest = manifest

    def validate(self, preparation: Preparation, reproduction: Reproduction) -> None:
        """Check preparation records and references on both revisions."""
        self._check_preparation(preparation)
        self._check_reproduction(reproduction)

    def require_ready_pilot(
        self,
        preparation: Preparation,
        registry: RequirementUnits,
    ) -> None:
        """Require retained normative evidence if the pilot claims readiness."""
        if preparation.status != 'ready':
            return
        if preparation.ambiguity is None:
            fail('ready pilot requires documented ambiguity')
        self._manifest.require_nonblank(
            {unit.rule_ref for unit in registry.units if unit.mandatory},
            'ready pilot requires a retained normative rule for each mandatory unit',
        )

    def _check_trace(self, check: PreparationCheck) -> None:
        self._manifest.require(check.evidence_ref, under=EVIDENCE_DIR)
        if check.evidence_ref == SOURCES or (check.exit_code == 0) != (
            check.outcome == _SUCCESS
        ):
            fail('invalid preparation check record')
        if (
            check.outcome == _TEST_FAILURE
            and not 0 < check.exit_code < _SIGNAL_EXIT_FLOOR
        ):
            fail('invalid preparation check record')

    def _check_preparation(self, preparation: Preparation) -> None:
        for path in preparation.evidence_refs:
            self._manifest.require(path)
        for trace in preparation.checks:
            self._check_trace(trace)
        recorded = unique_index(
            (check for check in preparation.checks if check.kind != 'other'),
            lambda check: check.kind,
            'readiness check',
        )
        if preparation.status == 'ready':
            self._require_ready_traces(recorded)

    def _require_ready_traces(self, recorded: Mapping[str, PreparationCheck]) -> None:
        evidence: set[str] = set()
        for kind, outcome in _READY_OUTCOMES:
            check = recorded.get(kind)
            if check is None or check.outcome != outcome:
                fail('ready preparation requires passing or fail-to-pass traces')
            evidence.add(check.evidence_ref)
        self._manifest.require_nonblank(
            evidence,
            'ready preparation requires nonempty check evidence',
        )

    def _check_reproduction(self, reproduction: Reproduction) -> None:
        if reproduction.baseline.revision == reproduction.fixed.revision:
            fail('reproduction requires different baseline and fixed revisions')
        controls = set(reproduction.control_tests)
        if (
            len(controls) != len(reproduction.control_tests)
            or reproduction.target_test in controls
        ):
            fail(
                'reproduction controls must be distinct from each other and the target'
            )
        self._manifest.require(reproduction.baseline.dependencies_ref)
        self._manifest.require(reproduction.fixed.dependencies_ref)
