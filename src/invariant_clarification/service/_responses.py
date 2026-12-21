"""Render application records without reading storage or changing the session."""

from collections.abc import Iterator
from dataclasses import dataclass

from invariant_clarification import (
    GeneratedVerificationSet,
    ImplementationAuthorization,
    PreparedCheckEvidence,
    RequirementRevision,
    assess_readiness,
)
from invariant_clarification.domain._traceability import revision_binding
from invariant_clarification.domain.enums import PropertyStatus
from invariant_clarification.domain.frozen import mutable_json
from invariant_clarification.service import models
from invariant_clarification.service._native_proof import Preparation
from invariant_clarification.service._project import Project


def readiness(project: Project) -> models.ReadinessResponse:
    """Keep failed checks distinct from missing evidence."""
    diagnostics = [
        models.ReadinessDiagnosticResponse(
            code=f'verification_{entry.code}'.lower(), message=entry.message
        )
        for entry in assess_readiness(project.verification).diagnostics
    ]
    if project.session.current_question is not None:
        diagnostics.append(
            models.ReadinessDiagnosticResponse(
                code='open_question',
                message='Resolve the current clarification question.',
            ),
        )
    if project.session.property_spec.status is not PropertyStatus.APPROVED:
        diagnostics.append(
            models.ReadinessDiagnosticResponse(
                code='rule_not_approved', message='Approve one candidate rule.'
            ),
        )
    if project.binding_error:
        diagnostics.append(
            models.ReadinessDiagnosticResponse(
                code=project.binding_error,
                message=(
                    'Check the workspace and reopen this project to revalidate G2.'
                    if project.binding_error.startswith('workspace_')
                    else 'Check the session database and reopen the current revision.'
                ),
            )
        )
    evidence = project.evidence
    if evidence is not None:
        requirement = project.verification.requirement_revision
        binding = revision_binding(requirement)
        diagnostics.extend(
            models.ReadinessDiagnosticResponse(
                code='prepared_check_failed', message=f'Check {check.check_id} failed.'
            )
            for check in evidence.checks
            if not check.prepared
            and check.scope == requirement.scope
            and revision_binding(check) == binding
        )
    if project.authorization is None:
        diagnostics.append(
            models.ReadinessDiagnosticResponse(
                code='g2_not_authorized',
                message='Create a traceable G2 implementation authorization.',
            ),
        )
    return models.ReadinessResponse(
        ready=not diagnostics,
        evidence_mode='demo' if project.preparation is Preparation.DEMO else 'native',
        diagnostics=diagnostics,
    )


def _requirement(requirement: RequirementRevision) -> models.RequirementResponse:
    return models.RequirementResponse(
        requirement_id=requirement.requirement_id,
        revision=requirement.revision,
        description=requirement.description,
        scope=requirement.scope,
        required_data=list(requirement.required_data),
        svc_ids=list(requirement.svc_ids),
        interpretation=requirement.interpretation,
        applicability_expression=requirement.applicability_expression,
        sufficiency_expression=requirement.sufficiency_expression,
        predicate_expression=requirement.predicate_expression,
    )


def _verification(
    verification: GeneratedVerificationSet,
) -> models.VerificationResponse:
    candidate = verification.candidate
    prop = verification.property
    wrapper = verification.wrapper
    return models.VerificationResponse(
        requirement_id=verification.requirement_id,
        requirement_revision=_requirement(verification.requirement_revision),
        revision=verification.revision,
        property=None
        if prop is None
        else models.PropertyResponse.model_validate(prop.to_dict()),
        candidate=None
        if candidate is None
        else models.CandidateResponse.model_validate(
            candidate.to_dict(enclosing_property=prop)
        ),
        wrapper=None
        if wrapper is None
        else models.WrapperResponse(
            requirement_id=wrapper.requirement_id,
            svc_ids=list(wrapper.svc_ids),
            generated_set_revision=wrapper.generated_set_revision,
            candidate=models.CandidateResponse.model_validate(
                wrapper.candidate.to_dict(enclosing_property=prop)
            ),
            supported_observation_shapes=list(wrapper.supported_observation_shapes),
        ),
        svc_ids=list(verification.svc_ids),
    )


def _prepared_check(
    check: PreparedCheckEvidence,
) -> models.PassingPreparedCheckResponse | models.ExpectedMismatchCheckResponse:
    payload: dict[str, object] = {
        'check_id': check.check_id,
        'change_id': check.change_id,
        'scope': check.scope,
        'requirement_id': check.requirement_id,
        'revision': check.revision,
        'svc_ids': list(check.svc_ids),
        'passed': check.passed,
    }
    if check.passed:
        return models.PassingPreparedCheckResponse.model_validate(payload)
    payload['expected_mismatch'] = check.expected_mismatch
    return models.ExpectedMismatchCheckResponse.model_validate(payload)


def _authorization(
    grant: ImplementationAuthorization, evidence_mode: models.EvidenceMode
) -> models.AuthorizationResponse:
    change = grant.change
    basis = grant.basis
    return models.AuthorizationResponse(
        level=grant.level,
        evidence_mode=evidence_mode,
        change=models.ChangeEvidenceResponse(
            change_id=change.change_id,
            scope=change.scope,
            requirement_id=change.requirement_id,
            revision=change.revision,
            svc_ids=list(change.svc_ids),
        ),
        basis=models.BasisEvidenceResponse(
            basis_id=basis.basis_id,
            scope=basis.scope,
            requirement_id=basis.requirement_id,
            revision=basis.revision,
            svc_ids=list(basis.svc_ids),
        ),
        requirement_revisions=[
            _requirement(entry) for entry in grant.requirement_revisions
        ],
        prepared_checks=[_prepared_check(check) for check in grant.prepared_checks],
        generated_set_revision=grant.generated_set_revision,
    )


@dataclass(frozen=True, slots=True)
class _Artifacts:
    project: Project
    verification: models.VerificationResponse
    grant: models.AuthorizationResponse | None

    def render(self, *, ready: bool) -> Iterator[dict[str, object]]:
        """Render local artifacts and the managed records bound to the grant."""
        requirement_id = self.verification.requirement_id
        yield self._local(
            f'{requirement_id}:verification-set',
            'verification_set_revision',
            'ready' if ready else 'blocked',
            self.verification,
        )
        for approval in self.project.session.approvals:
            yield self._local(
                approval.candidate_id,
                'approved_rule',
                'committed',
                models.ApprovedRuleResponse.model_validate(approval.to_dict()),
            )
        grant = self.grant
        if grant is None:
            return
        yield from self._managed(grant)
        session_id = self.project.session.session_id
        yield self._local(
            f'{session_id}:authorization',
            'g2_authorization',
            'authorized',
            grant,
        )

    def _managed(
        self, grant: models.AuthorizationResponse
    ) -> Iterator[dict[str, object]]:
        demo = grant.evidence_mode == 'demo'
        projected = {
            # Native Git contains references, not private rule material.
            'requirement': self.verification.requirement_revision if demo else None,
            'verification': self.verification if demo else None,
            'authorization': grant if demo else None,
            'change': grant.change,
            'decision': grant.basis,
        }
        for record in self.project.records:
            payload = mutable_json(record.payload)
            source_revision = record.source_verification_set_revision
            yield {
                'artifact_id': record.artifact_id,
                'revision_id': record.revision_id,
                'kind': record.kind,
                'project_id': record.project_id,
                'session_id': record.session_id,
                'source_verification_set_revision': source_revision,
                'status': record.status,
                'revision': record.revision,
                'payload': payload,
                'commit_id': record.commit_id,
                'changed_paths': list(record.changed_paths),
                'artifact': projected[record.kind],
            }

    def _local(
        self,
        identifier: str,
        kind: str,
        status: str,
        artifact: models.VerificationResponse
        | models.AuthorizationResponse
        | models.ApprovedRuleResponse,
    ) -> dict[str, object]:
        session = self.project.session
        return {
            'artifact_id': identifier,
            'revision_id': f'{identifier}:{session.revision}',
            'kind': kind,
            'project_id': session.project_id,
            'session_id': session.session_id,
            'source_verification_set_revision': self.verification.revision,
            'status': status,
            'revision': session.revision,
            'payload': artifact.model_dump(mode='json'),
            'artifact': artifact,
        }


def state_response(project: Project) -> models.StateResponse:
    """Expose the selected question directly and keep the original wire keys."""
    status = readiness(project)
    artifacts = _Artifacts(
        project,
        _verification(project.verification),
        None
        if project.authorization is None
        else _authorization(project.authorization, status.evidence_mode),
    )
    session = project.session
    observations = [entry.to_dict() for entry in session.evaluated_observations]
    question = session.current_question
    return models.StateResponse.model_validate(
        {
            'project_id': session.project_id,
            'session_id': session.session_id,
            'project_revision': session.revision,
            'session_revision': session.revision,
            'artifact_revision': session.revision,
            'property_spec': session.property_spec.to_dict(),
            'candidates': [entry.to_dict() for entry in session.candidates],
            'current_question': question.to_dict() if question else None,
            'observations': observations,
            'evaluated_observations': observations,
            'decisions': [entry.to_dict() for entry in session.decisions],
            'source_references': list(session.source_references),
            'readiness': status,
            'artifact_results': list(artifacts.render(ready=status.ready)),
            'verification_set': artifacts.verification,
            'authorization': artifacts.grant,
        },
    )
