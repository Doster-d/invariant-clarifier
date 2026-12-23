"""Exercise sequences of clarification transitions against an independent model."""

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.unit.fixtures import (
    make_candidate,
    make_candidates,
    make_observations,
    make_property,
    make_session,
)

from invariant_clarification.domain.candidates import OracleCandidate
from invariant_clarification.domain.enums import ClarificationAnswer
from invariant_clarification.session import ClarificationDecision, ClarificationSession

_ANSWER = ClarificationAnswer
_SELECT = 'select'
_FORBIDDEN = 'forbidden'
_FIRST = 'C1'
_OPERATIONS = (
    _SELECT,
    'empty',
    'defer',
    'accept',
    'reject',
    'propose',
    _FORBIDDEN,
    'artifact',
)
_MAX_EXAMPLES = 40
_MAX_STEPS = 12


class _HistoryModel:
    """The selected observation is F for C1 and P for C2 and every proposal."""

    def __init__(self) -> None:
        self.revision = 0
        self.questions: list[str] = []
        self.pending = False
        self.active = [_FIRST, 'C2']
        self.decisions: list[ClarificationDecision] = []
        self.sources: dict[str, None] = {}

    def selected(self, operation: str) -> str | None:
        """Selection consumes a revision only when no question is open."""
        if not self.pending:
            self.revision += 1
            if operation == _SELECT and {_FIRST, 'C2'} <= set(self.active):
                position = len(self.questions) + 1
                self.questions.append(f'session-1:q:{position}')
                self.pending = True
        return self.questions[-1] if self.pending else None

    def answered(
        self, question_id: str, operation: str, source: str
    ) -> ClarificationDecision:
        """Defer keeps a question open; accepted, rejected and proposed close it."""
        answer = _ANSWER(operation)
        excluded = ()
        proposed_id = None
        if answer is _ANSWER.ACCEPT:
            excluded = (_FIRST,)
        elif answer is _ANSWER.REJECT:
            excluded = tuple(
                candidate_id for candidate_id in self.active if candidate_id != _FIRST
            )
        elif answer is _ANSWER.PROPOSE:
            proposed_id = f'proposal-{question_id}'
            self.active.append(proposed_id)
        for candidate_id in excluded:
            self.active.remove(candidate_id)
        self.pending = answer is _ANSWER.DEFER
        self.revision += 1
        self.sources[source] = None
        decision = ClarificationDecision(
            question_id=question_id,
            answer=answer,
            source=source,
            basis='review of the example',
            excluded_candidate_ids=excluded,
            proposed_candidate_id=proposed_id,
            property_spec=make_property(),
        )
        self.decisions.append(decision)
        return decision

    def check(self, session: ClarificationSession) -> None:
        """Compare persisted decisions and eligibility to the tracked state."""
        self._check_pending(session)
        assert session.revision == self.revision
        assert [
            question.question_id for question in session.questions
        ] == self.questions
        active = [candidate.candidate_id for candidate in session.active_candidates]
        assert active == self.active
        assert session.decisions == tuple(self.decisions)
        assert session.source_references == tuple(self.sources)

    def _check_pending(self, session: ClarificationSession) -> None:
        current = session.current_question
        actual = current.question_id if current else None
        expected = self.questions[-1] if self.pending else None
        assert actual == expected


def _apply(session: ClarificationSession, model: _HistoryModel, operation: str) -> None:
    if operation in {_SELECT, 'empty'}:
        observations = make_observations()[1:] if operation == _SELECT else ()
        selected = session.select_question(observations)
        actual = selected.question_id if selected else None
        assert actual == model.selected(operation)
    elif operation == 'artifact':
        session.advance_revision()
        model.revision += 1
    else:
        _answer(session, model, operation)


def _answer(
    session: ClarificationSession, model: _HistoryModel, operation: str
) -> None:
    question_id = model.questions[-1] if model.questions else 'not-yet-selected'
    answer = _ANSWER.ACCEPT if operation == _FORBIDDEN else _ANSWER(operation)
    proposal = (
        make_candidate(f'proposal-{question_id}', 'Allow either outcome', 'true')
        if operation in {'propose', _FORBIDDEN}
        else None
    )
    if not model.pending or operation == _FORBIDDEN:
        _assert_answer_rejected(session, question_id, answer, proposal)
        return
    source = ('owner', 'reviewer')[model.revision % 2]
    actual = session.apply_answer(
        question_id,
        answer,
        source=source,
        basis='review of the example',
        proposed_candidate=proposal,
    )
    assert actual == model.answered(question_id, operation, source)


def _assert_answer_rejected(
    session: ClarificationSession,
    question_id: str,
    answer: ClarificationAnswer,
    proposal: OracleCandidate | None,
) -> None:
    before = session.to_dict()
    with pytest.raises(
        ValueError, match=r'question|candidate requires a proposal answer'
    ):
        session.apply_answer(question_id, answer, proposed_candidate=proposal)
    assert session.to_dict() == before


@SVCs(
    'invariant-clarification:SVC_CORE_0003',
    'invariant-clarification:SVC_CORE_0005',
    'invariant-clarification:SVC_CORE_APP_0002.3',
)
@settings(max_examples=_MAX_EXAMPLES)
@given(st.lists(st.sampled_from(_OPERATIONS), max_size=_MAX_STEPS))
def test_history_after_generated_transitions(operations: list[str]) -> None:
    """State and provenance follow the same rules across reconstruction at each step."""
    session = make_session(make_property(), make_candidates())
    model = _HistoryModel()
    for operation in operations:
        _apply(session, model, operation)
        session = ClarificationSession.from_dict(session.to_dict())
        model.check(session)
