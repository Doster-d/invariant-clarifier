"""Reject saved evaluation batches that cannot describe the recorded selection."""

from dataclasses import replace

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.unit.fixtures import (
    make_candidates,
    make_observations,
    make_property,
    make_session,
    question_for,
)

from invariant_clarification.domain.enums import Verdict
from invariant_clarification.session import ClarificationSession

_BATCH = 'evaluated_observations'


@SVCs('invariant-clarification:SVC_CORE_0005')
def test_open_question_requires_positive_batch() -> None:
    """An open question cannot come from an evaluation batch without opposition."""
    session = make_session(make_property(), make_candidates())
    question_for(session)
    session.advance_revision()
    row = session.evaluated_observations[0]
    unsplit = replace(
        row,
        evaluations=tuple(
            replace(entry, verdict=Verdict.P) for entry in row.evaluations
        ),
        score=0,
    )
    snapshot = {**session.to_dict(), _BATCH: [unsplit.to_dict()]}

    with pytest.raises(ValueError, match='distinguishing split'):
        ClarificationSession.from_dict(snapshot)


@SVCs('invariant-clarification:SVC_CORE_0005')
def test_unsplit_batch_requires_active_candidates() -> None:
    """A no-split result still records the evaluation of every active candidate."""
    candidates = tuple(
        replace(candidate, predicate_expression='true')
        for candidate in make_candidates()
    )
    session = make_session(make_property(), candidates)
    assert session.select_question(make_observations()) is None
    partial = tuple(
        replace(row, evaluations=row.evaluations[:1]).to_dict()
        for row in session.evaluated_observations
    )
    snapshot = {**session.to_dict(), _BATCH: list(partial)}

    with pytest.raises(ValueError, match='candidate set'):
        ClarificationSession.from_dict(snapshot)
