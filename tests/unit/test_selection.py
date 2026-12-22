"""Verify deterministic observation selection."""

from reqstool_python_decorators.decorators.decorators import SVCs
from tests.unit.fixtures import (
    make_candidate,
    make_candidates,
    make_observations,
    make_property,
    make_session,
)

from invariant_clarification import (
    DistinguishingQuestion,
    select_distinguishing_question,
)
from invariant_clarification.domain.enums import CandidateStatus

EXPECTED_OBSERVATIONS = 2


@SVCs('invariant-clarification:SVC_CORE_0002')
def test_selection_score_and_tie_break() -> None:
    """Select one reproducible question from the finite control set."""
    session = make_session(make_property(), make_candidates())
    question = session.select_question(make_observations())

    assert question is not None
    assert question.observation.value['result'] == [1, 3]
    assert len(session.evaluated_observations) == EXPECTED_OBSERVATIONS
    direct = select_distinguishing_question(
        session.active_candidates,
        make_observations(),
    )
    assert direct is not None
    assert (direct.observation, question.score) == (question.observation, 1)


def test_direct_selection_round_trips() -> None:
    """Keep the selected question serializable before a session assigns its ID."""
    direct = select_distinguishing_question(make_candidates(), make_observations())
    assert direct is not None
    assert DistinguishingQuestion.from_dict(direct.to_dict()) == direct


@SVCs('invariant-clarification:SVC_CORE_0002')
def test_selected_candidate_is_excluded() -> None:
    """Exclude a previously approved candidate from a later selection."""
    candidates = make_candidates()
    selected = candidates[0].with_status(CandidateStatus.SELECTED)
    replacement = make_candidate(
        'C3',
        'Keep one copy under a new revision',
        'result == [1, 2, 3]',
    )
    session = make_session(
        make_property(),
        (selected, candidates[1], replacement),
    )

    question = session.select_question((make_observations()[0],))

    assert question is not None
    assert {evaluation.candidate_id for evaluation in question.evaluations} == {
        'C2',
        'C3',
    }


@SVCs('invariant-clarification:SVC_CORE_0002')
def test_empty_split_advances_revision() -> None:
    """Persist an evaluated set even when it has no P/F split."""
    candidates = make_candidates()
    session = make_session(make_property(), (candidates[0],))

    question = session.select_question((make_observations()[0],))

    assert question is None
    assert session.revision == 1
    assert len(session.evaluated_observations) == 1


def test_selection_ignores_excluded_opposition() -> None:
    """Do not ask a question whose opposing verdict is no longer active."""
    excluded, active = make_candidates()
    candidates = (excluded.with_status(CandidateStatus.EXCLUDED), active)

    assert select_distinguishing_question(candidates, make_observations()) is None
