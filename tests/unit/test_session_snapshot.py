"""Verify restoration of typed session snapshot containers."""

from collections import UserList
from collections.abc import Mapping
from dataclasses import replace
from types import MappingProxyType
from typing import cast

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.unit.fixtures import (
    make_candidate,
    make_candidates,
    make_property,
    make_session,
    question_for,
)

from invariant_clarification.domain.enums import ClarificationAnswer, PropertyStatus
from invariant_clarification.domain.types import JsonObject, JsonValue
from invariant_clarification.session import ClarificationSession


def _alternate_containers(candidate: JsonValue) -> JsonValue:
    if isinstance(candidate, Mapping):
        return MappingProxyType(
            {key: _alternate_containers(entry) for key, entry in candidate.items()}
        )
    if isinstance(candidate, list):
        return UserList([_alternate_containers(entry) for entry in candidate])
    return candidate


@SVCs('invariant-clarification:SVC_CORE_0005')  # noqa: WPS226
def test_restore_snapshot_with_alternate_types() -> None:
    """Accept mappings and ordered sequences throughout a session snapshot."""
    session = make_session(make_property(), make_candidates())
    session.apply_answer(question_for(session).question_id, ClarificationAnswer.ACCEPT)
    snapshot = session.to_dict()
    alternate = cast(JsonObject, _alternate_containers(snapshot))

    restored = ClarificationSession.from_dict(alternate)

    assert restored.to_dict() == snapshot


@pytest.mark.parametrize(
    ('field', 'invalid_value', 'diagnostic'),
    [
        ('candidates', 'C1', 'candidates list required'),
        ('candidates', b'C1', 'candidates list required'),
        ('candidates', {'C1': 'candidate'}, 'candidates list required'),
        ('property_spec', [], 'object required'),
        ('current_question_id', 1, 'current question ID required'),
    ],
)
@SVCs('invariant-clarification:SVC_CORE_0005')
def test_restore_snapshot_rejects_invalid_field(
    field: str,
    invalid_value: JsonValue,
    diagnostic: str,
) -> None:
    """Reject invalid record collections and non-text question references."""
    session = make_session(make_property(), make_candidates())
    snapshot = {**session.to_dict(), field: invalid_value}

    with pytest.raises(TypeError, match=diagnostic):
        ClarificationSession.from_dict(snapshot)


@pytest.fixture
def session_with_history() -> ClarificationSession:
    """Record a proposal and start a new clarification against the expanded set."""
    session = make_session(make_property(), make_candidates())
    question = question_for(session)
    session.apply_answer(
        question.question_id,
        ClarificationAnswer.PROPOSE,
        proposed_candidate=make_candidate('C3', 'Keep a sorted set', 'true'),
    )
    question_for(session)
    return session


@pytest.mark.parametrize('point_to_closed', [True, False])
@SVCs('invariant-clarification:SVC_CORE_0005')
def test_restore_rejects_invalid_current_question(
    session_with_history: ClarificationSession,
    *,
    point_to_closed: bool,
) -> None:
    """Do not replace a bad question reference with the open question."""
    closed = session_with_history.questions[0]
    question_id = closed.question_id if point_to_closed else 'unknown'
    snapshot = {**session_with_history.to_dict(), 'current_question_id': question_id}

    with pytest.raises(ValueError, match='current question required'):
        ClarificationSession.from_dict(snapshot)


@SVCs('invariant-clarification:SVC_CORE_0005')
def test_restore_rejects_two_open_questions(
    session_with_history: ClarificationSession,
) -> None:
    """An explicit current reference cannot hide a second open question."""
    closed, opened = session_with_history.questions
    snapshot = {
        **session_with_history.to_dict(),
        'questions': [{**closed.to_dict(), 'open': True}, opened.to_dict()],
    }

    with pytest.raises(ValueError, match='one open question required'):
        ClarificationSession.from_dict(snapshot)


def test_fresh_session_rejects_approved_property() -> None:
    """Only restoring traced history may start a session already approved."""
    property_spec = replace(make_property(), status=PropertyStatus.APPROVED)

    with pytest.raises(ValueError, match='approved property requires stored history'):
        make_session(property_spec, make_candidates())
