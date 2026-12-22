"""Verify persisted score, revision, and session field boundaries."""

import pytest

from invariant_clarification.demo import duplicate_removal_session
from invariant_clarification.session import ClarificationSession
from invariant_clarification.session.records import (
    DistinguishingQuestion,
    EvaluatedObservation,
)

_SCORE = 'score'
_REVISION = 'revision'
_EVALUATED_OBSERVATIONS = 'evaluated_observations'
_SOURCE_REFERENCES = 'source_references'
_CURRENT_QUESTION_ID = 'current_question_id'


@pytest.mark.parametrize('bad_score', [True, 1.5], ids=['boolean', 'fractional'])
def test_record_scores_require_integers(*, bad_score: bool | float) -> None:
    """Reject booleans and fractions as scores in both persisted record types."""
    session, question = duplicate_removal_session()
    observation = session.evaluated_observations[0]

    # The audit oracle checks the exception type, not its diagnostic text.
    with pytest.raises(ValueError):  # noqa: PT011
        DistinguishingQuestion.from_dict({**question.to_dict(), _SCORE: bad_score})
    with pytest.raises(ValueError):  # noqa: PT011
        EvaluatedObservation.from_dict({**observation.to_dict(), _SCORE: bad_score})


@pytest.mark.parametrize('bad_revision', [True, 1.5], ids=['boolean', 'fractional'])
def test_session_revision_requires_an_integer(*, bad_revision: bool | float) -> None:
    """Reject booleans and fractions as persisted session revisions."""
    session, _ = duplicate_removal_session()
    snapshot = {**session.to_dict(), _REVISION: bad_revision}

    with pytest.raises(TypeError):
        ClarificationSession.from_dict(snapshot)


def test_legacy_snapshot_infers_open_question() -> None:
    """Restore the open question when optional session fields are absent."""
    session, question = duplicate_removal_session()
    snapshot = dict(session.to_dict())
    snapshot.pop(_EVALUATED_OBSERVATIONS)
    snapshot.pop(_SOURCE_REFERENCES)
    snapshot.pop(_CURRENT_QUESTION_ID)

    restored = ClarificationSession.from_dict(snapshot)

    assert restored.evaluated_observations == ()
    assert restored.source_references == ()
    assert restored.current_question == question


@pytest.mark.parametrize('field', ['questions', 'decisions', 'approvals', 'candidates'])
def test_snapshot_requires_record_lists(field: str) -> None:
    """Require record lists even when a session has no entries for some of them."""
    session, _ = duplicate_removal_session()
    snapshot = dict(session.to_dict())
    snapshot.pop(field)

    with pytest.raises(TypeError):
        ClarificationSession.from_dict(snapshot)
