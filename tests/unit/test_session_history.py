"""Check that restored clarification evidence matches its recorded transitions."""

from dataclasses import replace

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.unit.fixtures import (
    make_candidate,
    make_candidates,
    make_property,
    make_session,
    question_for,
)

from invariant_clarification.domain.enums import (
    CandidateStatus,
    ClarificationAnswer,
    Verdict,
)
from invariant_clarification.domain.observation import Observation
from invariant_clarification.domain.types import JsonObject
from invariant_clarification.session import ClarificationSession, DistinguishingQuestion

_QUESTIONS = 'questions'
_BATCH = 'evaluated_observations'
_DECISIONS = 'decisions'
_SOURCES = 'source_references'
_OWNER = 'owner'
_SECOND = 'C2'
_ASSISTANT = 'assistant'
_REVIEWER = 'reviewer'
_PROPOSE = ClarificationAnswer.PROPOSE


@pytest.fixture
def open_session() -> ClarificationSession:
    """Record the default fixture's observation batch and selected question."""
    session = make_session(make_property(), make_candidates())
    question_for(session)
    return session


@pytest.fixture
def later_session() -> ClarificationSession:
    """Select a second question after excluding the first candidate."""
    other = make_candidate('C3', 'Allow either outcome', 'true')
    session = make_session(make_property(), (*make_candidates(), other))
    first = question_for(session)
    session.apply_answer(first.question_id, ClarificationAnswer.ACCEPT)
    question_for(session)
    return session


def _assert_invalid(snapshot: JsonObject, reason: str) -> None:
    with pytest.raises(ValueError, match=reason):
        ClarificationSession.from_dict(snapshot)


class TestSelectionHistory:
    """Check that restored questions agree with their selection evidence."""

    @SVCs('invariant-clarification:SVC_CORE_0005')  # noqa: WPS226
    def test_open_question_verdicts_match_batch(
        self, open_session: ClarificationSession
    ) -> None:
        """Reject contradictory definite reports before a decision can use them."""
        recorded = self._opposite_reports(open_session.questions[0])
        snapshot = {**open_session.to_dict(), _QUESTIONS: [recorded.to_dict()]}

        _assert_invalid(snapshot, 'does not match the evaluation batch')

    @SVCs('invariant-clarification:SVC_CORE_0005')
    def test_open_question_must_win_its_batch(
        self, open_session: ClarificationSession
    ) -> None:
        """A matching alternative need not be the winner."""
        losing, _ = open_session.evaluated_observations
        other = replace(
            open_session.questions[0],
            observation=losing.observation,
            evaluations=losing.evaluations,
            score=losing.score,
        )
        snapshot = {**open_session.to_dict(), _QUESTIONS: [other.to_dict()]}

        _assert_invalid(snapshot, 'does not match the evaluation batch')

    @pytest.mark.parametrize('first', [True, 1.0], ids=['boolean', 'float'])
    @SVCs('invariant-clarification:SVC_CORE_0005')
    def test_selected_observation_keeps_json_types(
        self, open_session: ClarificationSession, *, first: bool | float
    ) -> None:
        """JSON true or 1.0 is not the selected observation's integer 1."""
        question = replace(
            open_session.questions[0],
            observation=Observation({'input': [first, 2, 2, 3], 'result': [1, 3]}),
        )
        snapshot = {**open_session.to_dict(), _QUESTIONS: [question.to_dict()]}

        _assert_invalid(snapshot, 'does not match the evaluation batch')

    @pytest.mark.parametrize('bad_id', ['unrelated', _SECOND])
    @SVCs('invariant-clarification:SVC_CORE_0005')
    def test_batch_rows_share_candidates(
        self, open_session: ClarificationSession, bad_id: str
    ) -> None:
        """An invalid nonwinning row is not hidden by a correct winning row."""
        losing, winner = open_session.evaluated_observations
        first, second = losing.evaluations
        losing = replace(
            losing, evaluations=(replace(first, candidate_id=bad_id), second)
        )
        snapshot = dict(open_session.to_dict())
        snapshot[_BATCH] = [losing.to_dict(), winner.to_dict()]

        _assert_invalid(snapshot, 'does not match the candidate set')

    @SVCs('invariant-clarification:SVC_CORE_0005')
    def test_consistent_evidence_is_not_replayed(
        self, open_session: ClarificationSession
    ) -> None:
        """Reading a self-consistent snapshot does not rerun its reports."""
        changed = self._opposite_reports(open_session.questions[0])
        earlier, selected = open_session.evaluated_observations
        selected = replace(selected, evaluations=changed.evaluations)
        snapshot = {
            **open_session.to_dict(),
            _QUESTIONS: [changed.to_dict()],
            _BATCH: [earlier.to_dict(), selected.to_dict()],
        }

        restored = ClarificationSession.from_dict(snapshot)

        assert restored.current_question == changed
        assert restored.to_dict() == snapshot

    @SVCs('invariant-clarification:SVC_CORE_0005')
    def test_nonempty_split_requires_question(
        self, open_session: ClarificationSession
    ) -> None:
        """A positive saved batch would have produced a question."""
        snapshot = dict(open_session.to_dict())
        snapshot.update({_QUESTIONS: [], 'current_question_id': None})

        _assert_invalid(snapshot, 'unrecorded selected question')

    def _opposite_reports(
        self, question: DistinguishingQuestion
    ) -> DistinguishingQuestion:
        failing, passing = question.evaluations
        assert failing.verdict is Verdict.F
        assert passing.verdict is Verdict.P
        return replace(
            question,
            evaluations=(
                replace(failing, verdict=Verdict.P),
                replace(passing, verdict=Verdict.F),
            ),
        )


class TestDecisionHistory:
    """Check that each recorded answer can explain its saved effects."""

    @pytest.mark.parametrize(
        'excluded',
        [[], [_SECOND], ['C1', 'C1']],
        ids=['unrecorded-exclusion', 'opposite-candidate', 'duplicated-exclusion'],
    )
    @SVCs('invariant-clarification:SVC_CORE_0005')
    def test_definite_answer_excludes_opposition(
        self, open_session: ClarificationSession, excluded: list[str]
    ) -> None:
        """A definite answer must agree with the recorded verdicts."""
        question = open_session.questions[0]
        decision = open_session.apply_answer(
            question.question_id, ClarificationAnswer.ACCEPT
        )
        snapshot = {
            **open_session.to_dict(),
            _DECISIONS: [{**decision.to_dict(), 'excluded_candidate_ids': excluded}],
        }

        _assert_invalid(snapshot, 'decision exclusions')

    @SVCs('invariant-clarification:SVC_CORE_0005')
    def test_repeated_exclusion(self, later_session: ClarificationSession) -> None:
        """Reject two individually consistent answers with a repeated exclusion."""
        first, second = later_session.questions
        previous = later_session.decisions[0]
        latest = later_session.apply_answer(
            second.question_id, ClarificationAnswer.ACCEPT
        )
        excluded = latest.excluded_candidate_ids
        assert excluded
        assert previous.excluded_candidate_ids != excluded
        first = replace(
            first,
            evaluations=tuple(
                replace(
                    entry,
                    verdict=Verdict.F if entry.candidate_id in excluded else Verdict.P,
                )
                for entry in first.evaluations
            ),
        )
        previous = replace(previous, excluded_candidate_ids=excluded)
        _assert_invalid(
            {
                **later_session.to_dict(),
                _QUESTIONS: [first.to_dict(), later_session.questions[1].to_dict()],
                _DECISIONS: [previous.to_dict(), latest.to_dict()],
            },
            'already excluded',
        )

    @pytest.mark.parametrize(
        ('answer', 'changes', 'reason'),
        [
            pytest.param(
                ClarificationAnswer.DEFER,
                {'excluded_candidate_ids': ['C0']},
                'decision exclusions',
                id='defer-cannot-exclude',
            ),
            pytest.param(
                _PROPOSE,
                {'excluded_candidate_ids': ['C0']},
                'proposal exclusions',
                id='exclusion-needs-conflict',
            ),
            pytest.param(
                _PROPOSE,
                {'proposed_candidate_id': _SECOND},
                'candidate does not match its introduction order',
                id='proposal-must-be-new',
            ),
        ],
    )
    @SVCs('invariant-clarification:SVC_CORE_0005')
    def test_nondefinite_answer_respects_transition(
        self, answer: ClarificationAnswer, changes: JsonObject, reason: str
    ) -> None:
        """Reject effects that the stored answer could not have caused."""
        inactive = make_candidate('C0', 'Already excluded', 'false')
        inactive = inactive.with_status(CandidateStatus.EXCLUDED)
        session = make_session(make_property(), (*make_candidates(), inactive))
        proposed = (
            make_candidate('C3', 'Allow either outcome', 'true')
            if answer is _PROPOSE
            else None
        )
        decision = session.apply_answer(
            question_for(session).question_id, answer, proposed_candidate=proposed
        )
        snapshot = {
            **session.to_dict(),
            _DECISIONS: [{**decision.to_dict(), **changes}],
        }

        _assert_invalid(snapshot, reason)

    @pytest.mark.parametrize(
        'changes',
        [
            {_SOURCES: [_OWNER, _OWNER]},
            {_SOURCES: ['someone else']},
            {_SOURCES: [_OWNER, _REVIEWER]},
            {_SOURCES: [_ASSISTANT, _OWNER]},
            {'revision': 1},
        ],
        ids=[
            'duplicate-source',
            'unrelated-source',
            'source-gap',
            'source-order',
            'too-few-revisions',
        ],
    )
    @SVCs('invariant-clarification:SVC_CORE_0005')
    def test_history_preserves_known_order(
        self, open_session: ClarificationSession, changes: JsonObject
    ) -> None:
        """Reject source or revision history inconsistent with the recorded events."""
        question_id = open_session.questions[0].question_id
        open_session.apply_answer(question_id, ClarificationAnswer.DEFER, source=_OWNER)
        open_session.apply_answer(
            question_id, ClarificationAnswer.DEFER, source=_ASSISTANT
        )
        open_session.apply_answer(
            question_id, ClarificationAnswer.ACCEPT, source=_REVIEWER
        )

        snapshot = {**open_session.to_dict(), **changes}
        _assert_invalid(snapshot, r'source references|session revision')

    @SVCs('invariant-clarification:SVC_CORE_0005')
    def test_sources_can_begin_with_a_legacy_suffix(
        self, open_session: ClarificationSession
    ) -> None:
        """A missing legacy prefix permits a source to recur after newer sources."""
        question_id = open_session.questions[0].question_id
        open_session.apply_answer(question_id, ClarificationAnswer.DEFER, source=_OWNER)
        snapshot = dict(open_session.to_dict())
        snapshot.pop(_SOURCES)
        restored = ClarificationSession.from_dict(snapshot)
        restored.apply_answer(question_id, ClarificationAnswer.DEFER, source=_ASSISTANT)
        restored.apply_answer(question_id, ClarificationAnswer.ACCEPT, source=_OWNER)

        reopened = ClarificationSession.from_dict(restored.to_dict())
        assert reopened.source_references == (_ASSISTANT, _OWNER)

    @pytest.mark.parametrize('transition', ['no-split', 'approval'])
    @SVCs('invariant-clarification:SVC_CORE_0005')
    def test_revision_counts_last_transition(
        self, open_session: ClarificationSession, transition: str
    ) -> None:
        """Both a nonempty no-split selection and approval require a revision."""
        question = open_session.current_question
        assert question is not None
        open_session.apply_answer(question.question_id, ClarificationAnswer.ACCEPT)
        if transition == 'approval':
            open_session.approve_rule(
                candidate_id=_SECOND,
                scope=open_session.property_spec.scope,
                source=_REVIEWER,
                basis='accepted example',
                question_id=question.question_id,
            )
        else:
            assert open_session.select_question((question.observation,)) is None

        snapshot = dict(open_session.to_dict())
        expected_revision = 3
        assert ClarificationSession.from_dict(snapshot).revision == expected_revision
        snapshot['revision'] = expected_revision - 1
        _assert_invalid(snapshot, 'session revision')

    @SVCs('invariant-clarification:SVC_CORE_0005')
    def test_legacy_question_without_saved_batch(
        self, open_session: ClarificationSession
    ) -> None:
        """Find the only open question without synthesizing absent evidence."""
        question = open_session.current_question
        assert question is not None
        snapshot = dict(open_session.to_dict())
        snapshot.pop(_BATCH)
        snapshot.pop('current_question_id')
        snapshot.pop(_SOURCES)
        restored = ClarificationSession.from_dict(snapshot)

        assert restored.current_question == question
        assert restored.evaluated_observations == ()
        assert restored.source_references == ()
        restored.apply_answer(question.question_id, ClarificationAnswer.DEFER)
        reopened = ClarificationSession.from_dict(restored.to_dict())
        assert reopened.current_question == question


class TestCandidateHistory:
    """Check candidate eligibility across selections, answers, and legacy replay."""

    @SVCs('invariant-clarification:SVC_CORE_0005')
    def test_later_question_cannot_restore_excluded(
        self, later_session: ClarificationSession
    ) -> None:
        """Only still-active candidates may appear in a later question."""
        earlier, later = later_session.questions
        proposal = make_candidate('C4', 'Alternative rule', 'true')
        later_session.apply_answer(
            later.question_id, _PROPOSE, proposed_candidate=proposal
        )
        altered = replace(
            later, evaluations=(earlier.evaluations[0], *later.evaluations), open=False
        )
        snapshot = dict(later_session.to_dict())
        snapshot[_QUESTIONS] = [earlier.to_dict(), altered.to_dict()]
        snapshot.pop(_BATCH)

        _assert_invalid(snapshot, 'question evaluations')

    @SVCs('invariant-clarification:SVC_CORE_0005')
    def test_older_question_keeps_active_candidate(
        self, later_session: ClarificationSession
    ) -> None:
        """A later survivor was already active before the first answer."""
        earlier, later = later_session.questions
        altered = replace(earlier, evaluations=earlier.evaluations[:-1])
        questions = [altered.to_dict(), later.to_dict()]

        with pytest.raises(ValueError, match='question evaluations'):
            ClarificationSession.from_dict(
                {**later_session.to_dict(), _QUESTIONS: questions}
            )

    @SVCs('invariant-clarification:SVC_CORE_0005')
    def test_legacy_replay_keeps_saved_error(
        self, later_session: ClarificationSession
    ) -> None:
        """Replay for older proposals must not replace a verdict already recorded."""
        proposal = make_candidate('C4', 'Read an unavailable position', 'input[9] == 1')
        later_session.apply_answer(
            later_session.questions[-1].question_id,
            _PROPOSE,
            proposed_candidate=proposal,
        )
        latest = question_for(later_session)
        assert latest.evaluations[-1].verdict is Verdict.ERROR
        later_session.apply_answer(latest.question_id, ClarificationAnswer.ACCEPT)
        snapshot = _legacy_error_snapshot(later_session)

        restored = ClarificationSession.from_dict(snapshot)

        evaluations = restored.questions[-1].evaluations
        assert evaluations[-1].verdict is Verdict.ERROR
        assert restored.active_candidates[-1].candidate_id == 'C4'
        assert restored.to_dict() == snapshot


def _legacy_error_snapshot(session: ClarificationSession) -> JsonObject:
    snapshot = dict(session.to_dict())
    candidates = [entry.to_dict() for entry in session.candidates]
    candidates[-1] = {**candidates[-1], 'predicate_expression': 'result == [1, 3]'}
    snapshot['candidates'] = candidates
    decisions = [entry.to_dict() for entry in session.decisions]
    introduced = replace(session.decisions[1], property_spec=None)
    decisions[1] = introduced.to_dict()
    snapshot[_DECISIONS] = decisions
    return snapshot
