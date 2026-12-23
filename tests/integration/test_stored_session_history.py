"""Exercise persisted clarification evidence through SQLite and the local service."""

from dataclasses import replace
from pathlib import Path

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.integration.session_history_fixtures import (
    database_dump,
    store_approval_with_open_question,
    store_with_snapshot,
)
from tests.unit.fixtures import (
    make_candidate,
    make_candidates,
    make_property,
    make_session,
    question_for,
)

from invariant_clarification.demo import duplicate_removal_session
from invariant_clarification.domain.enums import ClarificationAnswer, Verdict
from invariant_clarification.domain.errors import ProjectStateError, StoredStateError
from invariant_clarification.persistence.sqlite import SessionStore
from invariant_clarification.service.api import LocalVerificationService
from invariant_clarification.session import (
    ClarificationDecision,
    ClarificationSession,
    DistinguishingQuestion,
)


def _invalid_open_question_store(database: Path) -> tuple[SessionStore, str]:
    session, question = duplicate_removal_session()
    failing, passing = question.evaluations
    invalid_question = replace(
        question,
        evaluations=(
            replace(failing, verdict=Verdict.P),
            replace(passing, verdict=Verdict.F),
        ),
    )
    return (
        store_with_snapshot(database, session, questions=[invalid_question.to_dict()]),
        session.session_id,
    )


@pytest.mark.parametrize('reader', ['store', 'service'])
@pytest.mark.parametrize('malformed', ['conflicting-verdicts', 'open-after-approval'])
@SVCs('invariant-clarification:SVC_CORE_0005')
def test_invalid_question_is_not_a_new_session(
    tmp_path: Path, reader: str, malformed: str
) -> None:
    """Neither load nor first service open may bind or change invalid history."""
    database = tmp_path / 'state.sqlite3'
    store, session_id = (
        store_approval_with_open_question(database)
        if malformed == 'open-after-approval'
        else _invalid_open_question_store(database)
    )
    before = database_dump(database)

    if reader == 'store':
        with pytest.raises(StoredStateError, match='invalid stored session snapshot'):
            store.load(session_id)
    else:
        service = LocalVerificationService(database)
        with pytest.raises(StoredStateError, match='invalid stored session snapshot'):
            service.open_project(session_id=session_id)
        with pytest.raises(ProjectStateError, match='project is not open'):
            service.get_state()

    assert database_dump(database) == before


@SVCs(
    'invariant-clarification:SVC_CORE_0005',
    'invariant-clarification:SVC_CORE_APP_0003.2',
    'invariant-clarification:SVC_CORE_APP_0004.1',
)
def test_restart_recovers_state_and_history(tmp_path: Path) -> None:  # noqa: WPS210, WPS218
    """Reopen the latest answer without overwriting the earlier open question."""
    database = tmp_path / 'service.sqlite3'
    service = LocalVerificationService(database)
    initial = service.open_project()
    assert initial.current_question is not None
    answered = service.apply_answer(
        ClarificationAnswer.ACCEPT,
        initial.session_revision,
        initial.current_question.question_id,
    )
    assert (answered.session_revision, answered.decisions[0].answer) == (
        initial.session_revision + 1,
        ClarificationAnswer.ACCEPT,
    )
    restored = LocalVerificationService(database).open_project(
        answered.project_id, answered.session_id
    )
    assert restored == answered
    assert restored.decisions[0].property_spec == initial.property_spec
    assert restored.current_question is None

    earlier = SessionStore(database).load(
        initial.session_id, revision=initial.session_revision
    )
    assert earlier.current_question is not None
    assert (earlier.current_question.question_id, earlier.decisions) == (
        initial.current_question.question_id,
        (),
    )


_REVIEW = 'property owner'
_FIRST = 'C1'
_SECOND = 'C2'
_UNKNOWN = 'C3'
_INAPPLICABLE = 'C4'
_UNAVAILABLE = 'C5'
_PROPOSED = 'C6'
_INDEFINITE = (_UNKNOWN, _INAPPLICABLE, _UNAVAILABLE)
_ALL = (_FIRST, _SECOND, *_INDEFINITE)


def _session_with_all_verdicts() -> ClarificationSession:
    unknown = replace(
        make_candidate(_UNKNOWN, 'Needs more evidence', 'true'),
        sufficiency_expression='false',
    )
    inapplicable = replace(
        make_candidate(_INAPPLICABLE, 'Outside the scope', 'true'),
        applicability_expression='false',
    )
    unavailable = make_candidate(
        _UNAVAILABLE, 'Reads an unavailable position', 'input[9] == 1'
    )
    candidates = (*make_candidates(), unknown, inapplicable, unavailable)
    return make_session(make_property(), candidates)


def _round_trip_answer(
    database: Path, answer: ClarificationAnswer
) -> tuple[ClarificationSession, ClarificationDecision, DistinguishingQuestion]:
    store = SessionStore(database)
    session = _session_with_all_verdicts()
    question = question_for(session)
    session.apply_answer(
        question.question_id, ClarificationAnswer.DEFER, source=_REVIEW
    )
    store.save(session)
    session = store.load(session.session_id)
    proposed = (
        make_candidate(_PROPOSED, 'Allow either outcome', 'true')
        if answer is ClarificationAnswer.PROPOSE
        else None
    )
    decision = session.apply_answer(
        question.question_id,
        answer,
        source=_REVIEW,
        basis='observed output',
        proposed_candidate=proposed,
    )
    store.save(session)
    return store.load(session.session_id), decision, question


def _assert_restored_answer(
    restored: ClarificationSession,
    decision: ClarificationDecision,
    question: DistinguishingQuestion,
    excluded: tuple[str, ...],
) -> None:
    reports = restored.questions[0].evaluations
    assert tuple(entry.verdict for entry in reports) == (
        Verdict.F,
        Verdict.P,
        Verdict.U,
        Verdict.NA,
        Verdict.ERROR,
    )
    assert reports == question.evaluations
    assert restored.decisions[-1] == decision
    assert decision == replace(
        decision,
        excluded_candidate_ids=excluded,
        property_spec=make_property(),
        source=_REVIEW,
        basis='observed output',
        question_id=question.question_id,
    )


@SVCs(
    'invariant-clarification:SVC_CORE_0005',
    'invariant-clarification:SVC_CORE_APP_0002.3',
)
@pytest.mark.parametrize(
    ('answer', 'excluded', 'active_ids'),
    [
        (ClarificationAnswer.ACCEPT, (_FIRST,), (_SECOND, *_INDEFINITE)),
        (ClarificationAnswer.REJECT, (_SECOND,), (_FIRST, *_INDEFINITE)),
        (ClarificationAnswer.DEFER, (), _ALL),
        (ClarificationAnswer.PROPOSE, (), (*_ALL, _PROPOSED)),
    ],
)
def test_answer_effects_survive_sqlite_round_trip(
    tmp_path: Path,
    answer: ClarificationAnswer,
    excluded: tuple[str, ...],
    active_ids: tuple[str, ...],
) -> None:
    """Keep distinct U, NA and ERROR evidence across persisted answers."""
    restored, decision, question = _round_trip_answer(
        tmp_path / 'answer.sqlite3', answer
    )

    _assert_restored_answer(restored, decision, question, excluded)
    assert (
        tuple(entry.candidate_id for entry in restored.active_candidates) == active_ids
    )
    expected_current = question if answer is ClarificationAnswer.DEFER else None
    assert restored.current_question == expected_current
    assert restored.source_references == (_REVIEW,)
