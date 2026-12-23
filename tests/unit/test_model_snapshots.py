"""Verify JSON isolation and domain snapshot validation."""

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.unit.fixtures import make_candidates, make_property

from invariant_clarification.domain.candidates import OracleCandidate, Property
from invariant_clarification.domain.frozen import mutable_json
from invariant_clarification.domain.observation import Observation
from invariant_clarification.domain.types import JsonValue
from invariant_clarification.verification import RequirementRevision

_RESULT_KEY = 'result'


def test_observation_equality_respects_types() -> None:
    """An object is not a sequence of pairs and an array is not text."""
    observation = Observation.from_value({_RESULT_KEY: ['a', 'b']})

    assert observation.value != [(_RESULT_KEY, ['a', 'b'])]
    assert observation.value[_RESULT_KEY] != 'ab'


def test_mutable_json_is_an_independent_copy() -> None:
    """A writable serialization copy must not share nested source lists."""
    original: JsonValue = {_RESULT_KEY: ([1],)}
    copied = mutable_json(original)
    assert isinstance(copied, dict)
    groups = copied[_RESULT_KEY]
    assert isinstance(groups, list)
    first_group = groups[0]
    assert isinstance(first_group, list)

    groups.append([2])
    first_group.append(3)

    assert original == {_RESULT_KEY: ([1],)}


@pytest.mark.parametrize(
    ('model', 'diagnostic'),
    [
        (make_property(), 'property status string required'),
        (make_candidates()[0], 'status string required'),
    ],
)
@SVCs('invariant-clarification:SVC_CORE_0005')
def test_snapshot_status_requires_text(
    model: Property | OracleCandidate,
    diagnostic: str,
) -> None:
    """Reject a non-text status instead of defaulting or coercing it."""
    with pytest.raises(TypeError, match=diagnostic):
        type(model).from_dict({**model.to_dict(), 'status': True})


@pytest.mark.parametrize(
    ('requirement_id', 'svc_ids', 'diagnostic'),
    [
        ('demo:REQ 01', ('demo:SVC_01',), 'requirement_id must not contain whitespace'),
        ('demo:REQ_01', ('demo:SVC\t01',), 'svc_ids must not contain whitespace'),
        ('demo:REQ_01', (), 'svc_ids non-empty strings required'),
    ],
)
def test_requirement_rejects_bad_traceability(
    requirement_id: str,
    svc_ids: tuple[str, ...],
    diagnostic: str,
) -> None:
    """Reject ambiguous requirement and verification case references."""
    with pytest.raises(ValueError, match=diagnostic):
        RequirementRevision(
            requirement_id=requirement_id,
            revision=1,
            description='Return a list',
            scope='one list operation',
            required_data=(_RESULT_KEY,),
            svc_ids=svc_ids,
        )
