"""Keep interpretations attached to the property the user was asked about."""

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

from invariant_clarification.domain.candidates import OracleCandidate
from invariant_clarification.domain.enums import ClarificationAnswer, Verdict
from invariant_clarification.domain.observation import Observation
from invariant_clarification.session import ClarificationSession
from invariant_clarification.session.selection import select_distinguishing_question

_MISMATCH = 'property'


@pytest.fixture(params=['different-property', 'different-revision'])
def foreign_candidate(request: pytest.FixtureRequest) -> OracleCandidate:
    """Use a real competing interpretation, not a malformed expression."""
    original = make_candidates()[0]
    if request.param == 'different-property':
        return replace(original, property_id='sort')
    return replace(original, property_revision=original.property_revision + 1)


def test_session_rejects_foreign_candidate(foreign_candidate: OracleCandidate) -> None:
    """Matching revision numbers alone do not identify a property."""
    with pytest.raises(ValueError, match=_MISMATCH):
        make_session(make_property(), (foreign_candidate,))


def test_cannot_compare_unrelated_rules(foreign_candidate: OracleCandidate) -> None:
    """A different property cannot supply the opposing verdict for a question."""
    pair = foreign_candidate, make_candidates()[1]
    with pytest.raises(ValueError, match=_MISMATCH):
        select_distinguishing_question(pair, make_observations())


@SVCs('invariant-clarification:SVC_CORE_APP_0002.3')
def test_foreign_proposal_preserves_question(
    foreign_candidate: OracleCandidate,
) -> None:
    """A failed proposal must not consume the current question or a revision."""
    session = make_session(make_property(), make_candidates())
    question = question_for(session)
    before = session.to_dict()
    with pytest.raises(ValueError, match=_MISMATCH):
        session.apply_answer(
            question.question_id,
            ClarificationAnswer.PROPOSE,
            proposed_candidate=replace(foreign_candidate, candidate_id='third'),
        )
    assert session.to_dict() == before


@SVCs('invariant-clarification:SVC_CORE_0005')
def test_restore_rejects_foreign_candidate(foreign_candidate: OracleCandidate) -> None:
    """A stored candidate cannot be rebound by changing the enclosing property."""
    session = make_session(make_property(), make_candidates())
    snapshot = {
        **session.to_dict(),
        'candidates': [foreign_candidate.to_dict(), session.candidates[1].to_dict()],
    }
    with pytest.raises(ValueError, match=_MISMATCH):
        ClarificationSession.from_dict(snapshot)


def _scope_session() -> ClarificationSession:
    first, second = make_candidates()
    limited = replace(
        first,
        property_id=None,
        scope='batches starting with one',
        applicability_expression='input[0] == 1',
    )
    return make_session(make_property(), (limited, second))


@SVCs(
    'invariant-clarification:SVC_CORE_0001',
    'invariant-clarification:SVC_CORE_0002',
)
def test_candidate_scope_depends_on_input() -> None:
    """The same competing outputs only form a split inside the candidate scope."""
    session = _scope_session()
    inside = make_observations()[0]
    outside = Observation.from_value({**inside.to_dict(), 'input': [3, 2, 1]})

    assert session.select_question((outside,)) is None
    evaluated = session.evaluated_observations[0]
    assert evaluated.evaluations[0].verdict is Verdict.NA
    question = session.select_question((inside,))
    assert question is not None
    assert question.observation == inside
    assert session.candidates[0].property_id == session.property_spec.property_id
