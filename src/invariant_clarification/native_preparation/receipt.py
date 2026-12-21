"""Bind validated project files and prepared checks for publication."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath

from invariant_clarification.atdd_preparation import (
    PreparationEvidence,
    PreparationPlugin,
)
from invariant_clarification.domain.errors import fail
from invariant_clarification.native_preparation import (
    _native_check_files,
    _native_run_capture,
)
from invariant_clarification.native_preparation._file_digests import (
    FileDigests,
    FileSnapshotError,
    file_digests,
)
from invariant_clarification.native_preparation.check_binding import (
    NativeCaseResult,
    bind_native_checks,
)
from invariant_clarification.native_preparation.check_generation import NativeCheckPlan
from invariant_clarification.native_preparation.decision_binding import (
    NativeAuthorityPaths,
    NativeDecisionEvidence,
    NativeRuleStamp,
    bind_native_decision,
    native_rule_stamp,
)
from invariant_clarification.reqstool_binding import ReqstoolBinding
from invariant_clarification.verification import GeneratedVerificationSet

__all__ = (  # noqa: WPS410 - one interface for capture and validation
    'NativePreparationReceipt',
    'NativePreparationScope',
    'NativeReceiptError',
    'NativeRunEvidence',
    'make_native_receipt',
    'observe_native_run',
)

type _ExpectedExpressions = tuple[tuple[str, bytes], ...]


class NativeReceiptError(ValueError):
    """The native run or receipt does not establish the selected preparation."""


@dataclass(frozen=True, slots=True)
class NativePreparationScope:
    """Local operation and exact normative paths selected by the operator.

    Set ``rule_stamp`` to the selected rule when preparing a receipt for publication.
    """

    base_commit: str
    change_id: str
    decision_id: str
    verification_revision: int
    normative_paths: tuple[str, ...]
    session_id: str
    rule_scope: str
    required_data: tuple[str, ...]
    rule_stamp: NativeRuleStamp | None = None


@dataclass(frozen=True, slots=True)
class NativeRunEvidence:
    """Couple one external pytest run to the operation and tested file digests."""

    scope: NativePreparationScope
    tested_files: FileDigests
    report: PreparationEvidence


def observe_native_run(
    scope: NativePreparationScope,
    plans: Sequence[NativeCheckPlan],
    root: Path,
    run: Callable[[PreparationPlugin], int],
) -> NativeRunEvidence:
    """Observe pytest in the caller's exact, isolated target snapshot.

    The caller must stage the committed baseline and supply the isolated run.
    Taking snapshots before and after the callback is not process isolation.
    """
    paths = (*scope.normative_paths, *(path for plan in plans for path in plan.files))
    checks = (plan.goal.check for plan in plans)
    try:
        digests, report = _native_run_capture.capture_run(paths, checks, root, run)
    except FileSnapshotError as error:
        raise NativeReceiptError(*error.args) from error
    return NativeRunEvidence(scope, digests, report)


@dataclass(frozen=True, slots=True)
class NativePreparationReceipt:
    """Trusted verification evidence for the selected files and target baseline.

    This is not a caller-supplied MCP payload. Only receipts with the current
    rule stamp and an accepted native decision can be used to publish authorization.
    """

    scope: NativePreparationScope
    requirement: ReqstoolBinding
    checks: tuple[NativeCaseResult, ...]
    validated_files: FileDigests
    approval: NativeDecisionEvidence | None = None

    def as_record(self) -> dict[str, object]:
        """Serialize IDs, revisions, outcomes and digests, not normative content."""
        record: dict[str, object] = {
            'base_commit': self.scope.base_commit,
            'change_id': self.scope.change_id,
            'decision_id': self.scope.decision_id,
            'session_id': self.scope.session_id,
            'rule_scope': self.scope.rule_scope,
            'required_data': list(self.scope.required_data),
            'verification_revision': self.scope.verification_revision,
            'requirement_id': self.requirement.requirement_id,
            'requirement_revision': self.requirement.requirement_revision,
            'svc_revisions': dict(self.requirement.svc_revisions),
            'checks': [
                {
                    'svc_id': check.svc_id,
                    'node_id': check.node_id,
                    'outcome': check.outcome.value,
                }
                for check in self.checks
            ],
            'validated_files': dict(self.validated_files),
        }
        if self.approval is not None:
            record['native_approval'] = asdict(self.approval)
        if self.scope.rule_stamp is not None:
            record['rule_stamp'] = asdict(self.scope.rule_stamp)
        return record

    def require_publication(
        self, verification_set: GeneratedVerificationSet, files: Mapping[str, bytes]
    ) -> None:
        """Check exact prepared bytes, the rule, and its accepted native decision."""
        self.require_verification(verification_set, files)
        if self.approval is None:
            fail(NativeReceiptError, 'an accepted native decision is required for G2')
        if self.scope.rule_stamp is None:
            fail(NativeReceiptError, 'a selected native rule stamp is required for G2')
        stamp = native_rule_stamp(verification_set)
        if stamp != self.scope.rule_stamp:
            fail(
                NativeReceiptError, 'native decision does not approve the current rule'
            )
        current = bind_native_decision(
            self.scope.decision_id,
            self.scope.change_id,
            self.requirement,
            self.approval.paths,
            files,
            rule_stamp=stamp,
        )
        if current != self.approval:
            fail(
                NativeReceiptError, 'native decision differs from the prepared approval'
            )

    def require_files(self, files: Mapping[str, bytes]) -> None:
        """Reject edits that differ from the bytes used by native preparation."""
        if self.validated_files != file_digests(files):
            fail(
                NativeReceiptError, 'workspace edits differ from validated native files'
            )

    def require_verification(
        self, verification_set: GeneratedVerificationSet, files: Mapping[str, bytes]
    ) -> None:
        """Check that the tested CEL still matches the approved service rule."""
        self.require_files(files)
        candidate = verification_set.candidate
        if (
            candidate is None
            or verification_set.requirement_id != self.requirement.requirement_id
            or verification_set.revision != self.scope.verification_revision
        ):
            fail(NativeReceiptError, 'native preparation has a stale approved rule')
        if (candidate.scope, candidate.required_data) != (
            self.scope.rule_scope,
            self.scope.required_data,
        ):
            fail(NativeReceiptError, 'native preparation has a stale approved rule')
        self._verify_node_files(files, _native_check_files.cel_siblings(candidate))

    def _verify_node_files(
        self, files: Mapping[str, bytes], expected: _ExpectedExpressions
    ) -> None:
        for check in self.checks:
            path = PurePosixPath(check.node_id.partition('::')[0])
            if any(
                files.get(path.with_suffix(suffix).as_posix()) != expression
                for suffix, expression in expected
            ):
                fail(
                    NativeReceiptError,
                    'prepared CEL differs from the approved expressions',
                )


def make_native_receipt(  # noqa: PLR0913, WPS211
    scope: NativePreparationScope,
    requirement: ReqstoolBinding,
    plans: Sequence[NativeCheckPlan],
    observed: NativeRunEvidence,
    validated_files: Mapping[str, bytes],
    *,
    authority_paths: NativeAuthorityPaths | None = None,
) -> NativePreparationReceipt:
    """Join trusted native validation snapshots to external preparation evidence.

    Without ``authority_paths``, return evidence for verification only, not for
    publication. With authority paths, the observed scope must carry the
    selected rule stamp and the files must establish the accepted decision.
    The caller owns native validation, user approval, and isolation of the run.
    """
    stamp = scope.rule_stamp
    if authority_paths is not None and (
        stamp is None or stamp.revision != scope.verification_revision
    ):
        fail(NativeReceiptError, 'native authority needs the selected rule stamp')
    _require_generated_files(scope, requirement, plans, validated_files)
    digests = file_digests(validated_files)
    if observed.scope != scope or observed.tested_files != digests:
        fail(NativeReceiptError, 'validated files differ from the observed pytest run')
    return NativePreparationReceipt(
        scope=scope,
        requirement=requirement,
        checks=bind_native_checks(
            requirement, tuple(plan.goal for plan in plans), observed.report
        ),
        validated_files=digests,
        approval=(
            bind_native_decision(
                scope.decision_id,
                scope.change_id,
                requirement,
                authority_paths,
                validated_files,
                rule_stamp=stamp,
            )
            if authority_paths is not None and stamp is not None
            else None
        ),
    )


def _require_generated_files(
    scope: NativePreparationScope,
    requirement: ReqstoolBinding,
    plans: Sequence[NativeCheckPlan],
    validated_files: Mapping[str, bytes],
) -> None:
    paths = set(scope.normative_paths)
    if not paths or len(paths) != len(scope.normative_paths):
        fail(NativeReceiptError, 'select distinct normative project files first')
    identity = (
        requirement.requirement_id,
        scope.verification_revision,
        scope.rule_scope,
        scope.required_data,
    )
    for plan in plans:
        if (
            plan.requirement_id,
            plan.requirement_revision,
            plan.rule_scope,
            plan.required_data,
        ) != identity:
            fail(
                NativeReceiptError,
                'generated check has a different verification revision',
            )
        if any(
            path in paths or validated_files.get(path) != blob
            for path, blob in plan.files.items()
        ):
            fail(
                NativeReceiptError, 'validated files do not match the generated checks'
            )
        paths.update(plan.files)
    if paths != validated_files.keys():
        fail(NativeReceiptError, 'validated files do not match the approved file scope')
