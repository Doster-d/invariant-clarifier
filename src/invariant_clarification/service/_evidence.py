"""Bind external preparation evidence to a single verification revision."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import cast

from invariant_clarification import (
    DecisionBasisEvidence,
    GeneratedVerificationSet,
    ImplementationAuthorization,
    OpenSpecChangeEvidence,
    PreparedCheckEvidence,
    RequirementRevision,
    authorize_implementation,
)
from invariant_clarification.atdd_preparation import NodeOutcome
from invariant_clarification.domain import _traceability as traceability
from invariant_clarification.domain.errors import fail
from invariant_clarification.domain.validation import string_tuple
from invariant_clarification.native_preparation.receipt import (
    NativePreparationReceipt,
    NativeReceiptError,
)
from invariant_clarification.service._verification import reference, requirement_record
from invariant_clarification.service.models import DemoPreparedCheckRequest

_CHECKS = 'prepared_checks'


def _restore_check(source: object) -> PreparedCheckEvidence:
    if not isinstance(source, Mapping):
        fail(TypeError, 'prepared check mapping required')
    return PreparedCheckEvidence(
        check_id=cast(str, source.get('check_id')),
        change_id=cast(str, source.get('change_id')),
        scope=cast(str, source.get(traceability.SCOPE)),
        requirement_id=cast(str, source.get(traceability.REQUIREMENT_ID)),
        revision=cast(int, source.get(traceability.REVISION)),
        svc_ids=string_tuple(source.get(traceability.SVC_IDS), traceability.SVC_IDS),
        passed=cast(bool, source.get('passed')),
        expected_mismatch=cast(bool, source.get('expected_mismatch', False)),
    )


def _check_record(check: PreparedCheckEvidence) -> dict[str, object]:
    return {
        'check_id': check.check_id,
        'change_id': check.change_id,
        traceability.SCOPE: check.scope,
        traceability.REQUIREMENT_ID: check.requirement_id,
        traceability.REVISION: check.revision,
        traceability.SVC_IDS: list(check.svc_ids),
        'passed': check.passed,
        **({'expected_mismatch': True} if check.expected_mismatch else {}),
    }


@dataclass(frozen=True, slots=True)
class Evidence:
    """Keep the change, decision and outcomes together, including failed checks."""

    change: OpenSpecChangeEvidence
    basis: DecisionBasisEvidence
    checks: tuple[PreparedCheckEvidence, ...]

    @classmethod
    def demo(
        cls,
        requirement: RequirementRevision,
        checks: Sequence[Mapping[str, object] | DemoPreparedCheckRequest],
        change_id: str,
        basis_id: str,
    ) -> Evidence:
        """Only a trusted receipt can classify a failing test as a known mismatch."""
        if not checks or isinstance(checks, (str, bytes, bytearray)):
            fail(ValueError, 'prepared checks required')
        fields = (requirement.scope, *traceability.revision_binding(requirement))
        bindings = (
            OpenSpecChangeEvidence(change_id, *fields),
            DecisionBasisEvidence(basis_id, *fields),
        )
        prepared: list[PreparedCheckEvidence] = []
        for raw in checks:
            entry = (
                DemoPreparedCheckRequest.parse_entry(raw)
                if isinstance(raw, Mapping)
                else raw
            )
            if not isinstance(entry, DemoPreparedCheckRequest):
                fail(TypeError, 'prepared check mapping required')
            prepared.append(
                PreparedCheckEvidence(
                    check_id=entry.check_id,
                    change_id=entry.change_id,
                    scope=entry.scope,
                    requirement_id=entry.requirement_id,
                    revision=entry.revision,
                    svc_ids=string_tuple(entry.svc_ids, traceability.SVC_IDS),
                    passed=entry.passed,
                )
            )
        return cls._checked(*bindings, tuple(prepared), requirement=requirement)

    @classmethod
    def native(
        cls, receipt: NativePreparationReceipt, requirement: RequirementRevision
    ) -> Evidence:
        """Require every bound case, once per node, at its approved revision."""
        revisions = dict(receipt.requirement.svc_revisions)
        nodes = {case.node_id for case in receipt.checks}
        outcomes = (NodeOutcome.PASSED, NodeOutcome.EXPECTED_MISMATCH)
        if (
            not revisions
            or {case.svc_id for case in receipt.checks} != revisions.keys()
            or len(nodes) != len(receipt.checks)
            or any(
                revisions[case.svc_id] != case.svc_revision
                or case.outcome not in outcomes
                for case in receipt.checks
            )
        ):
            fail(NativeReceiptError, 'native receipt has incomplete or blocked cases')
        fields = (requirement.scope, *traceability.revision_binding(requirement))
        change_id = receipt.scope.change_id
        return cls(
            OpenSpecChangeEvidence(change_id, *fields),
            DecisionBasisEvidence(receipt.scope.decision_id, *fields),
            tuple(
                PreparedCheckEvidence(
                    case.node_id,
                    change_id,
                    *fields,
                    passed=case.outcome is NodeOutcome.PASSED,
                    expected_mismatch=case.outcome is NodeOutcome.EXPECTED_MISMATCH,
                )
                for case in receipt.checks
            ),
        )

    def authorize(
        self, verification: GeneratedVerificationSet
    ) -> ImplementationAuthorization:
        """Recheck the complete domain contract even on restored evidence."""
        return authorize_implementation(
            change=self.change,
            basis=self.basis,
            requirement_revisions=(verification.requirement_revision,),
            prepared_checks=self.checks,
            verification_set=verification,
        )

    @classmethod
    def restore(
        cls, snapshot: Mapping[str, object], requirement: RequirementRevision
    ) -> Evidence | None:
        """Decode stored evidence, distinguishing absence from invalid records."""
        change = snapshot.get('change')
        basis = snapshot.get('basis')
        checks = snapshot.get(_CHECKS)
        if change is None and basis is None and not checks:
            return None
        if not isinstance(change, dict) or not isinstance(basis, dict):
            fail(TypeError, 'prepared change and decision records required')
        if not isinstance(checks, list) or not checks:
            fail(ValueError, 'prepared checks required')
        return cls._checked(
            OpenSpecChangeEvidence(**change),
            DecisionBasisEvidence(**basis),
            tuple(_restore_check(entry) for entry in checks),
            requirement=requirement,
        )

    @classmethod
    def _checked(
        cls,
        change: OpenSpecChangeEvidence,
        basis: DecisionBasisEvidence,
        checks: tuple[PreparedCheckEvidence, ...],
        *,
        requirement: RequirementRevision,
    ) -> Evidence:
        evidence = cls(change, basis, checks)
        expected = traceability.revision_binding(requirement)
        for check in evidence.checks:
            if (
                check.change_id != evidence.change.change_id
                or check.scope != requirement.scope
                or traceability.revision_binding(check) != expected
            ):
                fail(ValueError, 'prepared check evidence does not match scope')
        return evidence


def change_record(change: OpenSpecChangeEvidence) -> dict[str, object]:
    """Expose the scope shared by the change and its prepared checks."""
    return {
        'change_id': change.change_id,
        traceability.SCOPE: change.scope,
        traceability.REQUIREMENT_ID: change.requirement_id,
        traceability.REVISION: change.revision,
        traceability.SVC_IDS: list(change.svc_ids),
    }


def basis_record(basis: DecisionBasisEvidence) -> dict[str, object]:
    """Preserve the external decision identity independently of the change ID."""
    return {
        'basis_id': basis.basis_id,
        traceability.SCOPE: basis.scope,
        traceability.REQUIREMENT_ID: basis.requirement_id,
        traceability.REVISION: basis.revision,
        traceability.SVC_IDS: list(basis.svc_ids),
    }


def evidence_record(evidence: Evidence | None) -> dict[str, object]:
    """Write explicit empty evidence when switching to native preparation."""
    return {
        'change': change_record(evidence.change) if evidence else None,
        'basis': basis_record(evidence.basis) if evidence else None,
        _CHECKS: [_check_record(check) for check in evidence.checks]
        if evidence
        else [],
    }


def authorization_record(
    authorization: ImplementationAuthorization | None, *, native: bool = False
) -> dict[str, object] | None:
    """Use external references instead of full requirements in native Git artifacts."""
    if authorization is None:
        return None
    serialize = reference if native else requirement_record
    return {
        'level': authorization.level,
        'change': change_record(authorization.change),
        'basis': basis_record(authorization.basis),
        'requirement_revisions': [
            serialize(revision) for revision in authorization.requirement_revisions
        ],
        _CHECKS: [_check_record(check) for check in authorization.prepared_checks],
        'generated_set_revision': authorization.generated_set_revision,
    }
