"""Bind externally validated native files and prepared checks before G2."""

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import PurePosixPath

from invariant_clarification._native_run_capture import (
    FileDigests,
    NativePreparationScope,
    NativeReceiptError,
    NativeRunEvidence,
    file_digests,
    observe_native_run,
)
from invariant_clarification.domain.errors import fail
from invariant_clarification.domain.verification import GeneratedVerificationSet
from invariant_clarification.native_check_binding import (
    NativeCaseResult,
    bind_native_checks,
)
from invariant_clarification.native_check_generation import NativeCheckPlan
from invariant_clarification.native_decision_binding import (
    NativeAuthorityPaths,
    NativeDecisionEvidence,
    bind_native_decision,
    native_rule_stamp,
)
from invariant_clarification.reqstool_binding import ReqstoolBinding

__all__ = (  # noqa: WPS410 - one interface for capture and validation
    'NativePreparationReceipt',
    'NativePreparationScope',
    'NativeReceiptError',
    'NativeRunEvidence',
    'make_native_receipt',
    'observe_native_run',
)

type _ExpectedExpressions = tuple[tuple[str, bytes], ...]
type _PlanIdentity = tuple[str, int, str, tuple[str, ...]]


@dataclass(frozen=True, slots=True)
class NativePreparationReceipt:
    """Trusted verification evidence for the approved files and target baseline.

    This is not a caller-supplied MCP payload. The component that ran native
    validators and pytest must construct it from the exact evaluated bytes.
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
        stamp = native_rule_stamp(verification_set)
        if stamp != self.scope.rule_stamp:
            fail(
                NativeReceiptError, 'native decision does not approve the current rule'
            )
        if self.approval is None:
            fail(NativeReceiptError, 'an accepted native decision is required for G2')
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
        expected = (
            ('applicability', candidate.applicability_expression.encode()),
            ('sufficiency', candidate.sufficiency_expression.encode()),
            ('predicate', candidate.predicate_expression.encode()),
        )
        self._verify_node_files(files, expected)

    def _verify_node_files(
        self, files: Mapping[str, bytes], expected: _ExpectedExpressions
    ) -> None:
        for check in self.checks:
            path = PurePosixPath(check.node_id.partition('::')[0])
            if any(
                files.get(path.with_suffix(f'.{kind}.cel').as_posix()) != expression
                for kind, expression in expected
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

    The caller owns native validation, user approval, and isolation of the
    test run. This function checks exact test contents and native case coverage.
    """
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
            None
            if authority_paths is None
            else _bind_approval(scope, requirement, authority_paths, validated_files)
        ),
    )


def _bind_approval(
    scope: NativePreparationScope,
    requirement: ReqstoolBinding,
    paths: NativeAuthorityPaths,
    files: Mapping[str, bytes],
) -> NativeDecisionEvidence:
    stamp = scope.rule_stamp
    if stamp is None or stamp.revision != scope.verification_revision:
        fail(
            NativeReceiptError,
            'native decision needs the selected verification revision',
        )
    return bind_native_decision(
        scope.decision_id, scope.change_id, requirement, paths, files, rule_stamp=stamp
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
        _add_plan_files(plan, identity, validated_files, paths)
    if paths != validated_files.keys():
        fail(NativeReceiptError, 'validated files do not match the approved file scope')


def _add_plan_files(
    plan: NativeCheckPlan,
    identity: _PlanIdentity,
    validated_files: Mapping[str, bytes],
    paths: set[str],
) -> None:
    generated = (
        plan.requirement_id,
        plan.requirement_revision,
        plan.rule_scope,
        plan.required_data,
    )
    if generated != identity:
        fail(
            NativeReceiptError, 'generated check has a different verification revision'
        )
    for path, blob in plan.files.items():
        if path in paths or validated_files.get(path) != blob:
            fail(
                NativeReceiptError, 'validated files do not match the generated checks'
            )
        paths.add(path)
