"""Translate between a selected interpretation and the persisted verification set."""

import json
from collections.abc import Mapping
from dataclasses import dataclass, replace
from hashlib import sha256
from typing import cast

from invariant_clarification import (
    AtddVerificationWrapper,
    GeneratedVerificationSet,
    RequirementRevision,
    generate_verification_set,
)
from invariant_clarification.domain import _traceability as traceability_fields
from invariant_clarification.domain import candidates, errors
from invariant_clarification.domain.enums import PropertyStatus
from invariant_clarification.domain.validation import (
    required_revision,
    required_string,
    string_tuple,
)
from invariant_clarification.session import ClarificationSession
from invariant_clarification.session.record_payload import as_object

_CANDIDATE = 'candidate'
_PROPERTY = 'property'
_REQUIREMENT_REVISION = 'requirement_revision'
_SHAPES = 'supported_observation_shapes'
_WRAPPER = 'wrapper'
_WRAPPER_REVISION = 'generated_set_revision'


def build_verification(
    session: ClarificationSession, traceability: tuple[str, tuple[str, ...]]
) -> GeneratedVerificationSet:
    """Leave the generated check incomplete if no interpretation is available."""
    if session.approvals:
        approved = session.approvals[-1].candidate_id
        selected = next(
            (entry for entry in session.candidates if entry.candidate_id == approved),
            None,
        )
    else:
        active = session.active_candidates
        # The control scenario initially presents C2, never a discarded interpretation.
        selected = next(
            (entry for entry in active if entry.candidate_id == 'C2'),
            active[0] if active else None,
        )
    prop = session.property_spec
    generated = generate_verification_set(
        RequirementRevision(
            requirement_id=traceability[0],
            revision=prop.revision,
            description=prop.description,
            scope=prop.scope,
            required_data=prop.required_data,
            svc_ids=traceability[1],
            interpretation=selected.interpretation if selected else None,
            applicability_expression=selected.applicability_expression
            if selected
            else None,
            sufficiency_expression=selected.sufficiency_expression
            if selected
            else None,
            predicate_expression=selected.predicate_expression if selected else None,
        ),
    )
    if prop.status is not PropertyStatus.APPROVED:
        return generated
    if selected is None or generated.candidate is None:
        return generated
    selected = replace(generated.candidate, status=selected.status)
    # Generation always supplies the property and pairs the wrapper with its candidate.
    return replace(
        generated,
        property=replace(
            cast(candidates.Property, generated.property),
            status=PropertyStatus.APPROVED,
        ),
        candidate=selected,
        wrapper=replace(
            cast(AtddVerificationWrapper, generated.wrapper), candidate=selected
        ),
    )


def reference(requirement: RequirementRevision) -> dict[str, object]:
    """Identify the external revision without copying private expressions to Git."""
    return {
        traceability_fields.REQUIREMENT_ID: requirement.requirement_id,
        traceability_fields.REVISION: requirement.revision,
        traceability_fields.SVC_IDS: list(requirement.svc_ids),
    }


def requirement_record(requirement: RequirementRevision) -> dict[str, object]:
    """Include the full rule in the local snapshot only."""
    return {
        **reference(requirement),
        traceability_fields.DESCRIPTION: requirement.description,
        traceability_fields.SCOPE: requirement.scope,
        traceability_fields.REQUIRED_DATA: list(requirement.required_data),
        'interpretation': requirement.interpretation,
        'applicability_expression': requirement.applicability_expression,
        'sufficiency_expression': requirement.sufficiency_expression,
        'predicate_expression': requirement.predicate_expression,
    }


def verification_record(verification: GeneratedVerificationSet) -> dict[str, object]:
    """Preserve missing components of a draft, including its optional wrapper."""
    wrapper = verification.wrapper
    prop = verification.property
    candidate = verification.candidate
    return {
        traceability_fields.REQUIREMENT_ID: verification.requirement_id,
        _REQUIREMENT_REVISION: requirement_record(verification.requirement_revision),
        traceability_fields.REVISION: verification.revision,
        _PROPERTY: prop.to_dict() if prop else None,
        _CANDIDATE: candidate.to_dict(enclosing_property=prop) if candidate else None,
        _WRAPPER: (
            None
            if wrapper is None
            else {
                traceability_fields.REQUIREMENT_ID: wrapper.requirement_id,
                traceability_fields.SVC_IDS: list(wrapper.svc_ids),
                _WRAPPER_REVISION: wrapper.generated_set_revision,
                _CANDIDATE: wrapper.candidate.to_dict(enclosing_property=prop),
                _SHAPES: list(
                    wrapper.supported_observation_shapes,
                ),
            }
        ),
        traceability_fields.SVC_IDS: list(verification.svc_ids),
    }


def verification_reference(verification: GeneratedVerificationSet) -> dict[str, object]:
    """Bind Git to exactly the verification set retained in SQLite."""
    encoded = json.dumps(verification_record(verification), sort_keys=True)
    return {
        **reference(verification.requirement_revision),
        'verification_sha256': sha256(encoded.encode()).hexdigest(),
    }


@dataclass(frozen=True, slots=True)
class _VerificationReader:
    source: Mapping[str, object]
    prop: candidates.Property | None

    def candidate(self, source: object) -> candidates.OracleCandidate:
        """Restore the owner implied by the enclosing generated artifact."""
        candidate = candidates.OracleCandidate.from_dict(as_object(source))
        if self.prop is not None and candidate.property_id is None:
            return replace(candidate, property_id=self.prop.property_id)
        return candidate

    def requirement(self) -> RequirementRevision:
        """Decode the stored rule, preserving optional empty expressions."""
        source = as_object(self.source.get(_REQUIREMENT_REVISION))
        return RequirementRevision(
            requirement_id=required_string(
                source.get(traceability_fields.REQUIREMENT_ID),
                traceability_fields.REQUIREMENT_ID,
            ),
            revision=required_revision(source.get(traceability_fields.REVISION)),
            description=required_string(
                source.get(traceability_fields.DESCRIPTION),
                traceability_fields.DESCRIPTION,
            ),
            scope=required_string(
                source.get(traceability_fields.SCOPE), traceability_fields.SCOPE
            ),
            required_data=string_tuple(
                source.get(traceability_fields.REQUIRED_DATA),
                traceability_fields.REQUIRED_DATA,
            ),
            svc_ids=string_tuple(
                source.get(traceability_fields.SVC_IDS), traceability_fields.SVC_IDS
            ),
            interpretation=cast(str | None, source.get('interpretation')),
            applicability_expression=cast(
                str | None, source.get('applicability_expression')
            ),
            sufficiency_expression=cast(
                str | None, source.get('sufficiency_expression')
            ),
            predicate_expression=cast(str | None, source.get('predicate_expression')),
        )

    def wrapper(self) -> AtddVerificationWrapper:
        """Decode the stored wrapper and its candidate."""
        source = as_object(self.source.get(_WRAPPER))
        return AtddVerificationWrapper(
            requirement_id=required_string(
                source.get(traceability_fields.REQUIREMENT_ID),
                traceability_fields.REQUIREMENT_ID,
            ),
            svc_ids=string_tuple(
                source.get(traceability_fields.SVC_IDS), traceability_fields.SVC_IDS
            ),
            generated_set_revision=required_revision(source.get(_WRAPPER_REVISION)),
            candidate=self.candidate(source.get(_CANDIDATE)),
            supported_observation_shapes=string_tuple(source.get(_SHAPES), _SHAPES),
        )


def read_verification(source: object) -> GeneratedVerificationSet:
    """Restore the stored wrapper rather than regenerating its scope from defaults."""
    if not isinstance(source, dict):
        errors.fail(TypeError, 'verification set artifact required')
    candidate = source.get(_CANDIDATE)
    property_payload = source.get(_PROPERTY)
    prop = (
        None
        if property_payload is None
        else candidates.Property.from_dict(as_object(property_payload))
    )
    reader = _VerificationReader(source, prop)
    return GeneratedVerificationSet(
        requirement_id=required_string(
            source.get(traceability_fields.REQUIREMENT_ID),
            traceability_fields.REQUIREMENT_ID,
        ),
        requirement_revision=reader.requirement(),
        revision=required_revision(source.get(traceability_fields.REVISION)),
        property=prop,
        candidate=None if candidate is None else reader.candidate(candidate),
        wrapper=None if source.get(_WRAPPER) is None else reader.wrapper(),
        svc_ids=string_tuple(
            source.get(traceability_fields.SVC_IDS),
            traceability_fields.SVC_IDS,
            allow_empty=True,
        ),
    )
