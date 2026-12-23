"""Verify persisted score, revision, and session field boundaries."""

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs

from invariant_clarification.demo import duplicate_removal_session
from invariant_clarification.session import ClarificationSession

_REVISION = 'revision'


@pytest.mark.parametrize(
    'bad_revision', [True, 1.5, -1], ids=['boolean', 'fractional', 'negative']
)
@SVCs('invariant-clarification:SVC_CORE_0005')
def test_restore_rejects_invalid_revision(*, bad_revision: int | float) -> None:
    """Reject bool, fractional, and negative persisted session revisions."""
    session, _ = duplicate_removal_session()
    snapshot = {**session.to_dict(), _REVISION: bad_revision}

    with pytest.raises(TypeError, match='non-negative revision'):
        ClarificationSession.from_dict(snapshot)


@pytest.mark.parametrize('field', ['questions', 'decisions', 'approvals', 'candidates'])
@SVCs('invariant-clarification:SVC_CORE_0005')
def test_snapshot_requires_record_lists(field: str) -> None:
    """Require record lists even when a session has no entries for some of them."""
    session, _ = duplicate_removal_session()
    snapshot = dict(session.to_dict())
    snapshot.pop(field)

    with pytest.raises(TypeError):
        ClarificationSession.from_dict(snapshot)
