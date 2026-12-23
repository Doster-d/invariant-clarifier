"""Exercise immutable session history across conflicting SQLite saves."""

from functools import partial
from pathlib import Path

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.unit.fixtures import (
    make_candidate,
    make_candidates,
    make_observations,
    make_property,
    make_session,
    question_for,
)

from invariant_clarification.domain.enums import ClarificationAnswer
from invariant_clarification.domain.errors import PersistenceConflictError
from invariant_clarification.persistence.sqlite import SessionStore

_SESSION_ID = 'session-1'
_DATABASE_NAME = 'state.sqlite3'
_APPROVED_SCOPE = 'lists with stable order'
_ANSWERED_REVISION = 2


@pytest.mark.parametrize('with_artifacts', [False, True], ids=['session', 'snapshot'])
@SVCs('invariant-clarification:SVC_CORE_APP_0003.1')  # noqa: WPS226
def test_stale_branch_conflicts(tmp_path: Path, *, with_artifacts: bool) -> None:
    """Replaying the old question is safe, but changing its saved answer is not."""
    store = SessionStore(tmp_path / _DATABASE_NAME)
    save = partial(store.save_snapshot, artifacts={}) if with_artifacts else store.save
    session = make_session(make_property(), make_candidates())
    question = question_for(session)
    save(session)
    session.apply_answer(question.question_id, ClarificationAnswer.ACCEPT)
    save(session)

    stale = store.load(_SESSION_ID, revision=1)
    save(stale)
    stale.apply_answer(question.question_id, ClarificationAnswer.REJECT)
    stale.approve_rule(
        candidate_id='C1',
        scope=_APPROVED_SCOPE,
        source='reviewer',
        basis='approved for this scope',
        question_id=question.question_id,
    )
    with pytest.raises(PersistenceConflictError):
        save(stale)

    assert store.revisions(_SESSION_ID) == (1, _ANSWERED_REVISION)
    assert store.load(_SESSION_ID).decisions[0].answer is ClarificationAnswer.ACCEPT
    assert store.load(_SESSION_ID, revision=1).current_question == question
    if with_artifacts:
        assert store.load_artifacts(_SESSION_ID)['revision'] == _ANSWERED_REVISION


@SVCs('invariant-clarification:SVC_CORE_APP_0003.1')
def test_saved_question_cannot_change(tmp_path: Path) -> None:
    """A fresh branch cannot reuse a saved question ID for different evidence."""
    store = SessionStore(tmp_path / _DATABASE_NAME)
    session = make_session(make_property(), make_candidates())
    branch = session.draft()
    first, second = make_observations()
    session.select_question((first,))
    store.save(session)
    branch.select_question((second,))
    branch.advance_revision()

    with pytest.raises(PersistenceConflictError):
        store.save(branch)

    assert store.load(_SESSION_ID).questions[0].observation == first


@SVCs('invariant-clarification:SVC_CORE_APP_0003.1')
def test_saved_approval_cannot_be_omitted(tmp_path: Path) -> None:
    """Keeping the accepted decision is not enough if the approval was recorded."""
    store = SessionStore(tmp_path / _DATABASE_NAME)
    session = make_session(make_property(), make_candidates())
    question = question_for(session)
    session.apply_answer(question.question_id, ClarificationAnswer.ACCEPT)
    stale = session.draft()
    session.approve_rule(
        candidate_id='C2',
        scope=_APPROVED_SCOPE,
        source='reviewer',
        basis='approved for this scope',
        question_id=question.question_id,
    )
    store.save(session)
    stale.advance_revision()
    stale.advance_revision()

    with pytest.raises(PersistenceConflictError):
        store.save(stale)

    assert store.load(_SESSION_ID).approvals[0].candidate_id == 'C2'


@SVCs('invariant-clarification:SVC_CORE_APP_0003.1')
def test_saved_proposal_keeps_its_predicate(tmp_path: Path) -> None:
    """Identical proposal decisions cannot stand for different predicates."""
    store = SessionStore(tmp_path / _DATABASE_NAME)
    session = make_session(make_property(), make_candidates())
    question = question_for(session)
    branch = session.draft()
    session.apply_answer(
        question.question_id,
        ClarificationAnswer.PROPOSE,
        proposed_candidate=make_candidate('C3', 'alternative rule', 'true'),
    )
    store.save(session)
    branch.apply_answer(
        question.question_id,
        ClarificationAnswer.PROPOSE,
        proposed_candidate=make_candidate('C3', 'alternative rule', 'false'),
    )
    branch.advance_revision()

    with pytest.raises(PersistenceConflictError):
        store.save(branch)

    assert store.load(_SESSION_ID).candidates[-1].predicate_expression == 'true'
