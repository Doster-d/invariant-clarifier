"""A session and the evidence that belongs to the same committed revision."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace

from invariant_clarification import (
    ClarificationSession,
    GeneratedVerificationSet,
    ImplementationAuthorization,
)
from invariant_clarification.domain.enums import PropertyStatus
from invariant_clarification.domain.errors import fail
from invariant_clarification.domain.frozen import same_json
from invariant_clarification.persistence import _native_snapshot
from invariant_clarification.persistence._artifact_records import ArtifactRecord
from invariant_clarification.service._evidence import (
    Evidence,
    authorization_record,
    basis_record,
    change_record,
    evidence_record,
)
from invariant_clarification.service._native_proof import NativeProof, Preparation
from invariant_clarification.service._verification import (
    build_verification,
    read_verification,
    reference,
    requirement_record,
    verification_record,
    verification_reference,
)

DEMO_TRACEABILITY = ('CORE_APP_0001', ('SVC_CORE_APP_0001',))
_GRANT = 'authorization'
_COMMIT = 'workspace_commit_id'
_NATIVE_MARKERS = frozenset((_native_snapshot.NATIVE_FILES, _native_snapshot.NATIVE))


def approved(session: ClarificationSession) -> bool:
    """A selected candidate alone does not grant permission to implement."""
    return (
        session.property_spec.status is PropertyStatus.APPROVED
        and session.current_question is None
        and bool(session.approvals)
    )


@dataclass(frozen=True, slots=True)
class Project:
    """Publish the session, checks and authorization as one in-memory value."""

    session: ClarificationSession
    verification: GeneratedVerificationSet
    evidence: Evidence | None = None
    authorization: ImplementationAuthorization | None = None
    preparation: NativeProof | Preparation = Preparation.DEMO
    records: tuple[ArtifactRecord, ...] = ()
    commit: str | None = None
    binding_error: str | None = None

    @classmethod
    def restore(
        cls, session: ClarificationSession, snapshot: dict[str, object]
    ) -> Project:
        """Derive G2 again from evidence before comparing it with the saved grant."""
        verification = read_verification(snapshot.get('verification_set'))
        try:
            evidence = Evidence.restore(snapshot, verification.requirement_revision)
        except (TypeError, ValueError):
            # A newer rule can supersede earlier checks. Only a saved grant
            # promises that its supporting evidence is present and valid.
            evidence = None
        commit = snapshot.get(_COMMIT)
        project = cls(
            session,
            verification,
            evidence,
            preparation=NativeProof.restore(snapshot),
            commit=commit if isinstance(commit, str) else None,
        )
        return project._restore_grant(snapshot)

    def with_authorization(self) -> Project:
        """Keep unsuccessful checks visible without granting G2."""
        if self.evidence is None or not approved(self.session):
            return self
        if self.preparation is Preparation.AWAITING:
            return self
        if not all(check.prepared for check in self.evidence.checks):
            return self
        try:
            grant = self.evidence.authorize(self.verification)
        except (TypeError, ValueError):
            return self
        return replace(self, authorization=grant)

    def snapshot(self) -> dict[str, object]:
        """Keep existing SQLite keys, including the empty native-mode marker."""
        snapshot = {
            'verification_set': verification_record(self.verification),
            _GRANT: authorization_record(self.authorization),
            **evidence_record(self.evidence),
        }
        if self.preparation is Preparation.AWAITING:
            snapshot[_native_snapshot.NATIVE] = {}
        elif isinstance(self.preparation, NativeProof):
            snapshot[_native_snapshot.NATIVE] = _native_snapshot.native_snapshot_record(
                self.preparation.receipt, self.preparation.files
            )
        return snapshot

    def bind(self, records: tuple[ArtifactRecord, ...], *, workspace: bool) -> Project:
        """Drop the grant on drift. Never let a missing proof re-enable demo checks."""
        change = next((row.payload for row in records if row.kind == 'change'), {})
        prepared = self.preparation
        if prepared is Preparation.DEMO and not _NATIVE_MARKERS.isdisjoint(change):
            prepared = Preparation.AWAITING
        bound = replace(self, records=records, preparation=prepared)
        if not self.authorization:
            if any(
                row.kind == _GRANT and row.revision == self.session.revision
                for row in records
            ):
                return replace(
                    bound, evidence=None, binding_error='invalid_prepared_checks'
                )
            return bound
        if workspace != bool(self.commit):
            return replace(bound, authorization=None)
        if not bound.matches_records():
            issue = 'workspace_drift' if workspace else 'invalid_managed_artifacts'
            return replace(bound, authorization=None, binding_error=issue)
        return bound

    def managed_payloads(self) -> dict[str, dict[str, object]]:
        """Project only references to private rule material in a native workspace."""
        grant = self.authorization
        if grant is None:
            fail(RuntimeError, 'authorization required for publication')
        change = change_record(grant.change)
        if isinstance(self.preparation, NativeProof):
            change[_native_snapshot.NATIVE] = self.preparation.receipt
        session_id = self.session.session_id
        return {
            **_rule_records(
                self.verification, native=isinstance(self.preparation, NativeProof)
            ),
            'change': _record(grant.change.change_id, change),
            'decision': _record(grant.basis.basis_id, basis_record(grant.basis)),
            _GRANT: {
                'artifact_id': f'{session_id}:authorization',
                'status': 'authorized',
                'payload': authorization_record(
                    grant, native=isinstance(self.preparation, NativeProof)
                ),
            },
        }

    def matches_records(self) -> bool:
        """Require one complete publication for the bound session and revision."""
        if self.preparation is Preparation.AWAITING:
            return False
        expected = self.managed_payloads()
        if len(self.records) != len(expected):
            return False
        for row in self.records:
            record = expected.pop(row.kind, None)
            if record is None or not _matches_record(self, row, record):
                return False
        return True

    def _restore_grant(self, snapshot: Mapping[str, object]) -> Project:
        demo = self.preparation is Preparation.DEMO
        trace = (
            DEMO_TRACEABILITY
            if demo
            else (self.verification.requirement_id, self.verification.svc_ids)
        )
        canonical = build_verification(self.session, trace)
        if self.verification != canonical:
            return replace(self, verification=canonical, evidence=None)
        saved = snapshot.get(_GRANT)
        if saved is None or snapshot.get('revision') != self.session.revision:
            return self
        validated = self.with_authorization()
        if not same_json(saved, authorization_record(validated.authorization)):
            return replace(self, evidence=None, binding_error='invalid_prepared_checks')
        return validated


def _matches_record(
    project: Project, row: ArtifactRecord, record: Mapping[str, object]
) -> bool:
    session = project.session
    if row.project_id != session.project_id or row.session_id != session.session_id:
        return False
    if (
        not same_json(row.revision, session.revision)
        or not same_json(
            row.source_verification_set_revision, project.verification.revision
        )
        or row.commit_id != project.commit
    ):
        return False
    if row.artifact_id != record['artifact_id'] or row.status != record['status']:
        return False
    if row.kind == 'change' and isinstance(project.preparation, NativeProof):
        files = row.payload.get(_native_snapshot.NATIVE_FILES)
        if project.commit is None or files != project.preparation.files:
            return False
    return _matches_payload(row, record['payload'])


def _matches_payload(row: ArtifactRecord, expected: object) -> bool:
    # Storage metadata on a supporting record is not part of its approved fields.
    if row.kind not in {_GRANT, 'verification'} and isinstance(expected, Mapping):
        return all(
            key in row.payload and same_json(row.payload[key], expected[key])
            for key in expected
        )
    return same_json(row.payload, expected)


def _record(identifier: str, payload: Mapping[str, object]) -> dict[str, object]:
    return {'artifact_id': identifier, 'status': 'committed', 'payload': payload}


def _rule_records(
    verification: GeneratedVerificationSet, *, native: bool
) -> dict[str, dict[str, object]]:
    requirement = verification.requirement_revision
    if native:
        required = reference(requirement)
        verified = verification_reference(verification)
    else:
        required = requirement_record(requirement)
        verified = verification_record(verification)
    return {
        'requirement': _record(requirement.requirement_id, required),
        'verification': _record(
            f'{verification.requirement_id}:verification', verified
        ),
    }
