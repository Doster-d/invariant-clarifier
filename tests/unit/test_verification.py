"""Verify requirement verification generation and readiness gates."""
# flake8: noqa: WPS110, WPS118, WPS218, WPS226

from dataclasses import replace
from typing import cast

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs

from invariant_clarification import (
    AtddVerificationResult,
    AtddVerificationWrapper,
    CandidateStatus,
    DecisionBasisEvidence,
    GeneratedVerificationSet,
    OpenSpecChangeEvidence,
    PreparedCheckEvidence,
    ReadinessDiagnostic,
    ReadinessResult,
    RequirementRevision,
    Verdict,
    assess_readiness,
    authorize_implementation,
    generate_verification_set,
)
from invariant_clarification.domain.candidates import OracleCandidate, Property
from invariant_clarification.domain.observation import Observation


def _revision() -> RequirementRevision:
    return RequirementRevision(
        requirement_id='CORE_APP_0001',
        revision=1,
        description='Return a result for each input.',
        scope='service operation',
        required_data=('input', 'result'),
        svc_ids=('SVC_CORE_APP_0001',),
        interpretation='Return the input unchanged.',
        applicability_expression='true',
        sufficiency_expression='true',
        predicate_expression='result == input || exception != null',
    )


def _missing_expression_revision() -> RequirementRevision:
    return RequirementRevision(
        requirement_id='CORE_APP_0001',
        revision=1,
        description='Return a result for each input.',
        scope='service operation',
        required_data=('input', 'result'),
        svc_ids=('SVC_CORE_APP_0001',),
    )


@SVCs('invariant-clarification:SVC_CORE_APP_0001.1')
def test_generation_is_traceable_and_deterministic() -> None:
    """Generate supplied expressions without deriving semantics from prose."""
    first = generate_verification_set(_revision())
    second = generate_verification_set(_revision())
    assert first == second
    assert first.property is not None
    assert first.candidate is not None
    assert first.property.revision == 1
    assert first.candidate.property_revision == 1
    assert first.candidate.applicability_expression == 'true'
    assert first.candidate.predicate_expression == (
        'result == input || exception != null'
    )
    assert first.requirement_id == 'CORE_APP_0001'
    assert first.svc_ids == ('SVC_CORE_APP_0001',)


@SVCs('invariant-clarification:SVC_CORE_APP_0001.1')
def test_generation_keeps_missing_expressions_draft() -> None:
    """Leave semantic artifacts absent until expressions are supplied."""
    verification_set = generate_verification_set(_missing_expression_revision())

    assert verification_set.property is not None
    assert verification_set.candidate is None
    assert verification_set.wrapper is None

    readiness = assess_readiness(verification_set)

    assert not readiness.ready
    assert {diagnostic.code for diagnostic in readiness.diagnostics} >= {
        'MISSING_EXPRESSION',
        'MISSING_CANDIDATE',
        'MISSING_WRAPPER',
    }
    change, basis, checks = _authorization_evidence(verification_set)
    with pytest.raises(ValueError, match='readiness'):
        authorize_implementation(
            change=change,
            basis=basis,
            prepared_checks=checks,
            requirement_revisions=(verification_set.requirement_revision,),
            verification_set=verification_set,
        )


@SVCs('invariant-clarification:SVC_CORE_APP_0001.2')
def test_wrapper_returns_traceable_result_for_return_and_exception() -> None:
    """Evaluate return and expected-exception observations through CEL."""
    verification_set = generate_verification_set(_revision())
    assert verification_set.wrapper is not None
    return_result = verification_set.wrapper.verify(
        Observation.from_value({'input': 1, 'result': 1}),
    )
    exception_result = verification_set.wrapper.verify(
        Observation.from_value({'exception': {'type': 'ValueError'}}),
    )

    assert isinstance(return_result, AtddVerificationResult)
    assert return_result.verdict is Verdict.P
    assert exception_result.verdict is Verdict.P
    assert return_result.requirement_id == 'CORE_APP_0001'
    assert return_result.generated_set_revision == verification_set.revision


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
def test_readiness_accepts_equal_restored_wrapper_candidate() -> None:
    """Accept an equal candidate restored as a distinct immutable record."""
    verification_set = generate_verification_set(_revision())
    candidate = verification_set.candidate
    assert candidate is not None
    restored_candidate = OracleCandidate.from_dict(candidate.to_dict())
    assert restored_candidate == candidate
    assert restored_candidate is not candidate
    wrapper = AtddVerificationWrapper(
        requirement_id=verification_set.requirement_id,
        svc_ids=verification_set.svc_ids,
        generated_set_revision=verification_set.revision,
        candidate=restored_candidate,
    )
    restored_set = verification_set.__class__(
        requirement_id=verification_set.requirement_id,
        requirement_revision=verification_set.requirement_revision,
        revision=verification_set.revision,
        property=verification_set.property,
        candidate=candidate,
        wrapper=wrapper,
        svc_ids=verification_set.svc_ids,
    )

    readiness = assess_readiness(restored_set)

    assert readiness.ready


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
def test_readiness_blocks_incomplete_and_mismatched_sets() -> None:
    """Report incomplete fields and candidate revision mismatches."""
    verification_set = generate_verification_set(_revision())
    incomplete = verification_set.__class__(
        requirement_id=verification_set.requirement_id,
        requirement_revision=verification_set.requirement_revision,
        revision=verification_set.revision,
        property=Property(
            property_id='property',
            revision=1,
            description='description',
            scope='scope',
            required_data=('input',),
        ),
        candidate=OracleCandidate(
            candidate_id='candidate',
            interpretation='interpretation',
            property_revision=2,
            scope='scope',
            required_data=('input',),
            applicability_expression='true',
            sufficiency_expression='true',
            predicate_expression='true',
            status=CandidateStatus.ACTIVE,
        ),
        wrapper=None,
        svc_ids=(),
    )

    result = assess_readiness(incomplete)

    assert not result.ready
    assert {diagnostic.code for diagnostic in result.diagnostics} >= {
        'MISSING_SVC_ID',
        'PROPERTY_REVISION_MISMATCH',
        'MISSING_WRAPPER',
    }


@SVCs('invariant-clarification:SVC_CORE_APP_0001.4')
def test_authorization_requires_ready_set_and_valid_basis() -> None:
    """Create G2 authorization only for a complete prepared change."""
    verification_set = generate_verification_set(_revision())
    change, basis, checks = _authorization_evidence(verification_set)
    authorization = authorize_implementation(
        change=change,
        basis=basis,
        prepared_checks=checks,
        requirement_revisions=(verification_set.requirement_revision,),
        verification_set=verification_set,
    )

    assert authorization.level == 'G2'
    assert authorization.change_id == 'change-1'

    with pytest.raises(ValueError, match='readiness'):
        authorize_implementation(
            change=change,
            basis=basis,
            prepared_checks=(),
            requirement_revisions=(verification_set.requirement_revision,),
            verification_set=verification_set,
        )


@SVCs('invariant-clarification:SVC_CORE_APP_0001.1')
def test_missing_revision_is_rejected() -> None:
    """Reject an accepted requirement without a positive revision."""
    with pytest.raises(ValueError, match='revision'):
        RequirementRevision(
            requirement_id='CORE_APP_0001',
            revision=0,
            description='description',
            scope='scope',
            required_data=('input',),
            svc_ids=('SVC_CORE_APP_0001',),
        )


@SVCs('invariant-clarification:SVC_CORE_APP_0001.2')
def test_wrapper_reports_observation_errors_and_unsupported_shapes() -> None:
    """Keep observation-shape failures as ERROR diagnostics."""
    verification_set = generate_verification_set(_revision())
    wrapper = verification_set.wrapper
    assert wrapper is not None

    observation_error = wrapper.verify({'observation_error': 'bad'})
    unsupported_shape = wrapper.verify(['not', 'an', 'object'])

    assert observation_error.verdict is Verdict.ERROR
    assert unsupported_shape.verdict is Verdict.ERROR
    with pytest.raises(ValueError, match='unsupported observation shape'):
        type(wrapper)(
            requirement_id=wrapper.requirement_id,
            svc_ids=wrapper.svc_ids,
            generated_set_revision=wrapper.generated_set_revision,
            candidate=wrapper.candidate,
            supported_observation_shapes=('return', 'stream'),
        )


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
def test_readiness_reports_empty_expression() -> None:
    """Report a candidate that loses one required CEL expression."""
    verification_set = generate_verification_set(_revision())
    candidate = verification_set.candidate
    assert candidate is not None
    object.__setattr__(candidate, 'predicate_expression', '')

    readiness = assess_readiness(verification_set)

    assert not readiness.ready
    assert any(item.code == 'EMPTY_EXPRESSION' for item in readiness.diagnostics)


@SVCs('invariant-clarification:SVC_CORE_APP_0001.2')
def test_wrapper_rejects_non_candidate_cleanly() -> None:
    """Reject an invalid candidate before CEL evaluation."""
    with pytest.raises(TypeError, match='candidate'):
        AtddVerificationWrapper(
            requirement_id='CORE_APP_0001',
            svc_ids=('SVC_CORE_APP_0001',),
            generated_set_revision=1,
            candidate=cast(OracleCandidate, object()),
        )


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
def test_readiness_reports_invalid_wrapped_candidate() -> None:
    """Report a corrupted wrapper binding without raising AttributeError."""
    verification_set = generate_verification_set(_revision())
    wrapper = verification_set.wrapper
    assert wrapper is not None
    object.__setattr__(wrapper, 'candidate', cast(OracleCandidate, object()))

    readiness = assess_readiness(verification_set)

    assert not readiness.ready
    assert any(
        item.code == 'INVALID_WRAPPER_CANDIDATE' for item in readiness.diagnostics
    )


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
def test_readiness_reports_cross_record_mismatches() -> None:
    """Report every broken binding between generated records."""
    verification_set = generate_verification_set(_revision())
    requirement = verification_set.requirement_revision
    property_model = verification_set.property
    candidate = verification_set.candidate
    wrapper = verification_set.wrapper
    assert property_model is not None
    assert candidate is not None
    assert wrapper is not None

    object.__setattr__(verification_set, 'requirement_id', 'OTHER')
    object.__setattr__(verification_set, 'revision', 2)
    object.__setattr__(verification_set, 'svc_ids', ('SVC_OTHER',))
    object.__setattr__(property_model, 'revision', 2)
    object.__setattr__(property_model, 'scope', 'other scope')
    object.__setattr__(property_model, 'required_data', ('other',))
    object.__setattr__(candidate, 'property_revision', 3)
    object.__setattr__(candidate, 'scope', 'candidate scope')
    object.__setattr__(candidate, 'required_data', ('candidate',))
    object.__setattr__(candidate, 'applicability_expression', 'false')
    object.__setattr__(candidate, 'sufficiency_expression', 'true')
    object.__setattr__(candidate, 'predicate_expression', 'true')
    object.__setattr__(wrapper, 'requirement_id', 'wrapper requirement')
    object.__setattr__(wrapper, 'svc_ids', ('SVC_WRAPPER',))
    object.__setattr__(wrapper, 'generated_set_revision', 4)
    object.__setattr__(
        wrapper,
        'candidate',
        OracleCandidate(
            candidate_id='other',
            interpretation='other',
            property_revision=1,
            scope='service operation',
            required_data=('input', 'result'),
            applicability_expression='true',
            sufficiency_expression='true',
            predicate_expression='true',
        ),
    )
    object.__setattr__(requirement, 'applicability_expression', 'true')
    object.__setattr__(requirement, 'sufficiency_expression', 'false')
    object.__setattr__(requirement, 'predicate_expression', 'result == input')

    readiness = assess_readiness(verification_set)
    codes = {item.code for item in readiness.diagnostics}

    assert {
        'SET_REQUIREMENT_ID_MISMATCH',
        'SET_REVISION_MISMATCH',
        'SET_SVC_IDS_MISMATCH',
        'PROPERTY_REVISION_MISMATCH',
        'PROPERTY_SCOPE_MISMATCH',
        'PROPERTY_REQUIRED_DATA_MISMATCH',
        'CANDIDATE_SCOPE_MISMATCH',
        'CANDIDATE_REQUIRED_DATA_MISMATCH',
        'WRAPPER_REQUIREMENT_ID_MISMATCH',
        'WRAPPER_SVC_IDS_MISMATCH',
        'WRAPPER_REVISION_MISMATCH',
        'WRAPPER_CANDIDATE_MISMATCH',
        'APPLICABILITY_EXPRESSION_MISMATCH',
        'SUFFICIENCY_EXPRESSION_MISMATCH',
        'PREDICATE_EXPRESSION_MISMATCH',
    } <= codes


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
def test_readiness_compiles_all_expressions_independently() -> None:
    """Report invalid later CEL even when applicability is false."""
    verification_set = generate_verification_set(_revision())
    candidate = verification_set.candidate
    assert candidate is not None
    object.__setattr__(candidate, 'applicability_expression', 'false')
    object.__setattr__(candidate, 'sufficiency_expression', 'result ==')
    object.__setattr__(candidate, 'predicate_expression', 'result ==')

    readiness = assess_readiness(verification_set)

    assert not readiness.ready
    technical_errors = [
        item.message
        for item in readiness.diagnostics
        if item.code == 'TECHNICAL_ORACLE_ERROR'
    ]
    assert {message.split(':', 1)[0] for message in technical_errors} == {
        'sufficiency',
        'predicate',
    }


@SVCs('invariant-clarification:SVC_CORE_APP_0001.2')
def test_expected_exception_string_preserves_svc_traceability() -> None:
    """Keep string exception observations and wrapper SVC IDs unchanged."""
    verification_set = generate_verification_set(_revision())
    assert verification_set.wrapper is not None

    result = verification_set.wrapper.verify(
        {'input': 1},
        expected_exception='ValueError',
    )

    assert result.verdict is Verdict.P
    assert result.svc_ids == verification_set.svc_ids


@SVCs('invariant-clarification:SVC_CORE_APP_0001.4')
def test_authorization_rejects_unbound_revision_and_scope() -> None:
    """Keep authorization bound to the exact revision and scope."""
    verification_set = generate_verification_set(_revision())
    revision = verification_set.requirement_revision
    unbound_revision = RequirementRevision(
        requirement_id=revision.requirement_id,
        revision=revision.revision + 1,
        description=revision.description,
        scope=revision.scope,
        required_data=revision.required_data,
        svc_ids=revision.svc_ids,
        interpretation=revision.interpretation,
        applicability_expression=revision.applicability_expression,
        sufficiency_expression=revision.sufficiency_expression,
        predicate_expression=revision.predicate_expression,
    )

    change, basis, checks = _authorization_evidence(verification_set)
    with pytest.raises(ValueError, match='exact'):
        authorize_implementation(
            change=change,
            basis=basis,
            prepared_checks=checks,
            requirement_revisions=(unbound_revision,),
            verification_set=verification_set,
        )
    bad_change = OpenSpecChangeEvidence(
        change_id=change.change_id,
        scope='other scope',
        requirement_id=revision.requirement_id,
        revision=revision.revision,
        svc_ids=revision.svc_ids,
    )
    with pytest.raises(ValueError, match='scope'):
        authorize_implementation(
            change=bad_change,
            basis=basis,
            prepared_checks=checks,
            requirement_revisions=(revision,),
            verification_set=verification_set,
        )


def _authorization_evidence(
    verification_set: GeneratedVerificationSet,
) -> tuple[
    OpenSpecChangeEvidence,
    DecisionBasisEvidence,
    tuple[PreparedCheckEvidence, ...],
]:
    """Build validated evidence for one generated verification set."""
    revision = verification_set.requirement_revision
    change = OpenSpecChangeEvidence(
        change_id='change-1',
        scope=revision.scope,
        requirement_id=revision.requirement_id,
        revision=revision.revision,
        svc_ids=revision.svc_ids,
    )
    basis = DecisionBasisEvidence(
        basis_id='decision-1',
        scope=revision.scope,
        requirement_id=revision.requirement_id,
        revision=revision.revision,
        svc_ids=revision.svc_ids,
    )
    checks = (
        PreparedCheckEvidence(
            check_id='check-1',
            change_id=change.change_id,
            scope=revision.scope,
            requirement_id=revision.requirement_id,
            revision=revision.revision,
            svc_ids=revision.svc_ids,
            passed=True,
        ),
    )
    return change, basis, checks


def test_required_data_rejects_unknown_evaluator_variables() -> None:
    """Reject requirement fields that CEL cannot supply."""
    with pytest.raises(ValueError, match='supported'):
        RequirementRevision(
            requirement_id='CORE_APP_0001',
            revision=1,
            description='description',
            scope='scope',
            required_data=('unknown',),
            svc_ids=('SVC_CORE_APP_0001',),
        )


def test_wrapper_returns_error_for_disabled_observation_shape() -> None:
    """Return ERROR when a caller uses a shape outside wrapper support."""
    verification_set = generate_verification_set(_revision())
    assert verification_set.candidate is not None
    wrapper = AtddVerificationWrapper(
        requirement_id=verification_set.requirement_id,
        svc_ids=verification_set.svc_ids,
        generated_set_revision=verification_set.revision,
        candidate=verification_set.candidate,
        supported_observation_shapes=('return',),
    )

    result = wrapper.verify({'exception': 'ValueError'})

    assert result.verdict is Verdict.ERROR
    assert any('shape' in message for message in result.diagnostics)


def test_readiness_result_requires_consistent_ready_flag() -> None:
    """Reject readiness records whose flag disagrees with diagnostics."""
    diagnostic = ReadinessDiagnostic(code='missing', message='missing')
    with pytest.raises(ValueError, match='ready'):
        ReadinessResult(ready=True, diagnostics=(diagnostic,))


def test_authorization_requires_validated_evidence() -> None:
    """Authorize only with typed, passed, traceable evidence."""
    verification_set = generate_verification_set(_revision())
    change, basis, checks = _authorization_evidence(verification_set)

    authorization = authorize_implementation(
        change=change,
        basis=basis,
        prepared_checks=checks,
        requirement_revisions=(verification_set.requirement_revision,),
        verification_set=verification_set,
    )

    assert authorization.level == 'G2'
    assert authorization.basis == basis
    assert authorization.prepared_checks == checks


def test_authorization_distinguishes_expected_red() -> None:
    """Authorize a prepared expected failure without reporting a passing check."""
    verification_set = generate_verification_set(_revision())
    change, basis, checks = _authorization_evidence(verification_set)
    expected = replace(checks[0], passed=False, expected_mismatch=True)

    authorization = authorize_implementation(
        change=change,
        basis=basis,
        prepared_checks=(expected,),
        requirement_revisions=(verification_set.requirement_revision,),
        verification_set=verification_set,
    )

    assert authorization.level == 'G2'
    assert not authorization.prepared_checks[0].passed
    assert authorization.prepared_checks[0].expected_mismatch
    with pytest.raises(ValueError, match='not technically prepared'):
        authorize_implementation(
            change=change,
            basis=basis,
            prepared_checks=(replace(expected, expected_mismatch=False),),
            requirement_revisions=(verification_set.requirement_revision,),
            verification_set=verification_set,
        )


def test_authorization_rejects_unrelated_extra_revision() -> None:
    """Reject authorization evidence that includes another revision."""
    verification_set = generate_verification_set(_revision())
    change, basis, checks = _authorization_evidence(verification_set)
    extra = RequirementRevision(
        requirement_id='CORE_APP_0002',
        revision=1,
        description='other',
        scope='service operation',
        required_data=('input',),
        svc_ids=('SVC_CORE_APP_0002',),
    )

    with pytest.raises(ValueError, match='exact'):
        authorize_implementation(
            change=change,
            basis=basis,
            prepared_checks=checks,
            requirement_revisions=(verification_set.requirement_revision, extra),
            verification_set=verification_set,
        )
