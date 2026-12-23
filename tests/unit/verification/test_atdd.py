"""Verify ATDD observations and result records."""

from dataclasses import replace
from typing import cast

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.unit.verification.fixtures import REQUIREMENT_ID, SVC_IDS, make_revision

from invariant_clarification import (
    AtddVerificationResult,
    Verdict,
    assess_readiness,
    generate_verification_set,
)
from invariant_clarification.domain.observation import Observation

_EXPECTED_EXCEPTION = 'ValueError'
_EXCEPTION = 'exception'
_INPUT_KEY = 'input'


@SVCs(
    'invariant-clarification:SVC_CORE_APP_0001',
    'invariant-clarification:SVC_CORE_APP_0001.2',  # noqa: WPS226
)
def test_wrapper_evaluates_return_and_exception() -> None:
    """Evaluate return and expected-exception observations through CEL."""
    verification_set = generate_verification_set(make_revision())
    wrapper = verification_set.wrapper
    assert wrapper is not None
    returned = wrapper.verify(Observation.from_value({_INPUT_KEY: 1, 'result': 1}))
    raised = wrapper.verify(
        Observation.from_value({_EXCEPTION: {'type': _EXPECTED_EXCEPTION}}),
    )

    assert isinstance(returned, AtddVerificationResult)
    assert (returned.verdict, raised.verdict) == (Verdict.P, Verdict.P)
    assert returned.requirement_id == REQUIREMENT_ID
    assert returned.generated_set_revision == verification_set.revision


@SVCs(
    'invariant-clarification:SVC_CORE_APP_0001.2',  # noqa: WPS226
    'invariant-clarification:SVC_CORE_APP_0002.1',
)
def test_wrapper_reports_invalid_observations() -> None:
    """Keep observation-shape failures distinct from oracle mismatches."""
    wrapper = generate_verification_set(make_revision()).wrapper
    assert wrapper is not None

    observed_error = wrapper.verify(
        {_INPUT_KEY: 1, 'result': 1, 'observation_error': 'bad'}
    )
    non_object = cast(dict[str, object], ['not', 'an', 'object'])
    unsupported = wrapper.verify(non_object)

    assert observed_error.verdict is Verdict.ERROR
    assert observed_error.diagnostics[0].startswith('observation-error:')
    assert unsupported.verdict is Verdict.ERROR
    with pytest.raises(ValueError, match='unsupported observation shape'):
        replace(wrapper, supported_observation_shapes=('return', 'stream'))


@pytest.mark.parametrize('as_exception', [False, True])
@SVCs('invariant-clarification:SVC_CORE_APP_0001.2')  # noqa: WPS226
def test_wrapper_reports_cyclic_observation(*, as_exception: bool) -> None:
    """Keep traceability when an observation or exception override contains a cycle."""
    wrapper = generate_verification_set(make_revision()).wrapper
    assert wrapper is not None
    cyclic: dict[str, object] = {}
    cyclic['nested'] = cyclic

    checked = (
        wrapper.verify({}, expected_exception=cyclic)
        if as_exception
        else wrapper.verify(cyclic)
    )

    assert checked.verdict is Verdict.ERROR
    assert checked.evaluation is None
    assert (
        checked.requirement_id,
        checked.svc_ids,
        checked.generated_set_revision,
    ) == (wrapper.requirement_id, wrapper.svc_ids, wrapper.generated_set_revision)
    assert any('cyclic' in diagnostic for diagnostic in checked.diagnostics)


@pytest.mark.parametrize('observation', [{'input': 1}, {_EXCEPTION: 'RuntimeError'}])
@SVCs('invariant-clarification:SVC_CORE_APP_0001.2')  # noqa: WPS226
def test_exception_override_preserves_svc_ids(observation: dict[str, object]) -> None:
    """Use the override as observed data even when the observation has an exception."""
    verification_set = generate_verification_set(
        replace(make_revision(), predicate_expression='exception == "ValueError"'),
    )
    assert verification_set.wrapper is not None

    checked = verification_set.wrapper.verify(
        Observation.from_value(observation),
        expected_exception=_EXPECTED_EXCEPTION,
    )

    assert checked.verdict is Verdict.P
    assert checked.svc_ids == verification_set.svc_ids


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
def test_partial_wrapper_blocks_readiness() -> None:
    """An incomplete wrapper both rejects observations and blocks readiness."""
    artifacts = generate_verification_set(make_revision())
    assert artifacts.wrapper is not None
    returns_only = replace(artifacts.wrapper, supported_observation_shapes=('return',))

    checked = returns_only.verify({_EXCEPTION: _EXPECTED_EXCEPTION})

    assert checked.verdict is Verdict.ERROR
    assert any('shape' in message for message in checked.diagnostics)

    readiness = assess_readiness(replace(artifacts, wrapper=returns_only))

    assert not readiness.ready
    assert any(
        entry.code == 'UNSUPPORTED_OBSERVATION_SHAPE' for entry in readiness.diagnostics
    )


@SVCs('invariant-clarification:SVC_CORE_APP_0001.2')  # noqa: WPS226
def test_invalid_exception_override() -> None:
    """An invalid override is not a return or an expected exception."""
    wrapper = generate_verification_set(
        replace(make_revision(), predicate_expression='exception.type == "ValueError"'),
    ).wrapper
    assert wrapper is not None
    observation = Observation.from_value({_EXCEPTION: {'type': 'RuntimeError'}})

    wrong_type = cast(str, [_EXPECTED_EXCEPTION])
    invalid = wrapper.verify(observation, expected_exception=wrong_type)
    recovered = wrapper.verify(
        observation,
        expected_exception={'type': _EXPECTED_EXCEPTION},
    )

    assert invalid == AtddVerificationResult(
        requirement_id=REQUIREMENT_ID,
        svc_ids=SVC_IDS,
        generated_set_revision=1,
        verdict=Verdict.ERROR,
        diagnostics=('expected_exception string or object required',),
    )
    assert recovered.verdict is Verdict.P
    assert wrapper.verify(observation).verdict is Verdict.F


@pytest.mark.parametrize(
    ('overrides', 'message'),
    [
        ({'evaluation': {'verdict': 'P'}}, 'evaluation record required'),
        ({'verdict': 'P'}, 'verdict required'),
    ],
)
def test_atdd_rejects_unrestored_result_fields(
    overrides: dict[str, object],
    message: str,
) -> None:
    """A serialized evaluation or verdict cannot stand in for its domain record."""
    wrapper = generate_verification_set(make_revision()).wrapper
    assert wrapper is not None
    checked = wrapper.verify({'input': 1, 'result': 1})
    assert checked.verdict is Verdict.P
    assert checked.evaluation is not None

    with pytest.raises(TypeError, match=message):
        replace(checked, **overrides)
