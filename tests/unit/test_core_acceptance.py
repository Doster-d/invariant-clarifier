"""Verify ranked splits, alternative outputs, and neutral verdicts through the core."""

from dataclasses import replace

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.unit.fixtures import (
    make_candidate,
    make_candidates,
    make_observations,
    make_property,
    make_session,
)

from invariant_clarification import Observation, OracleCandidate
from invariant_clarification.domain.enums import (
    ClarificationAnswer,
    PropertyStatus,
    Verdict,
)

_KEEP_COPY = 'C1'
_REMOVE_REPEATED = 'C2'
_BALANCED_SCORE = 2
_NEUTRAL_VERDICTS = frozenset((Verdict.U, Verdict.NA, Verdict.ERROR))
_INPUT_KEY = 'input'
_RESULT_KEY = 'result'


@pytest.mark.parametrize('observation_step', [1, -1], ids=['as-given', 'reversed'])
@SVCs(
    'invariant-clarification:SVC_CORE_0002',
    'invariant-clarification:SVC_CORE_0003',
    'invariant-clarification:SVC_CORE_APP_0002.2',
)
def test_score_outweighs_simplicity(observation_step: int) -> None:
    """Use the longer 2/2 split over the shorter 3/1 split before excluding F."""
    observations = make_observations()
    session = make_session(
        make_property(),
        (
            *make_candidates(),
            make_candidate(
                'C3',
                'Retain the singleton values',
                '1 in result && 3 in result',
            ),
            make_candidate('C4', 'Omit the repeated value', '!(2 in result)'),
        ),
    )

    question = session.select_question(observations[::observation_step])

    assert question is not None
    assert (question.observation, question.score) == (observations[0], _BALANCED_SCORE)
    scores = tuple(entry.score for entry in session.evaluated_observations)
    assert scores == (_BALANCED_SCORE, 1)[::observation_step]

    decision = session.apply_answer(question.question_id, ClarificationAnswer.ACCEPT)

    assert set(decision.excluded_candidate_ids) == {_REMOVE_REPEATED, 'C4'}
    assert {candidate.candidate_id for candidate in session.active_candidates} == {
        _KEEP_COPY,
        'C3',
    }


@pytest.mark.parametrize('step', [1, -1])
@SVCs(
    'invariant-clarification:SVC_CORE_0002',
    'invariant-clarification:SVC_CORE_APP_0002.2',
)
def test_three_candidates_break_tie_by_simplicity(step: int) -> None:
    """Prefer shorter examples, then break equal-length ties independent of order."""
    session = make_session(
        make_property(),
        (*make_candidates(), make_candidate('C3', 'Allow either list', 'true')),
    )
    _, shorter = make_observations()
    observations = (
        Observation.from_value(
            {_INPUT_KEY: [0, 1, 2, 2, 3], _RESULT_KEY: [1, 3]},
        ),
        shorter,
        Observation.from_value({_INPUT_KEY: [3, 2, 2, 1], _RESULT_KEY: [1, 3]}),
    )
    chosen = session.select_question(observations[::step])
    assert chosen is not None
    assert chosen.observation == shorter
    assert tuple(entry.score for entry in session.evaluated_observations) == (1, 1, 1)


@SVCs(
    'invariant-clarification:SVC_CORE_0001',
    'invariant-clarification:SVC_CORE_0003',
    'invariant-clarification:SVC_CORE_0004',
    'invariant-clarification:SVC_CORE_APP_0002',
)
def test_multiple_valid_outputs_stay_unapproved() -> None:
    """Accept either input member, reject an outsider, and leave the rule open."""
    property_spec = replace(
        make_property(),
        property_id='select-item',
        description='Select an item from the input list',
    )
    any_item = replace(
        make_candidate('any-item', 'Return any member of the input', 'result in input'),
        property_id=property_spec.property_id,
    )
    session = make_session(
        property_spec,
        (
            any_item,
            replace(
                any_item,
                candidate_id='first-item',
                interpretation='Return the first item',
                predicate_expression='result == input[0]',
            ),
        ),
    )
    observations = tuple(
        Observation.from_value({_INPUT_KEY: ['east', 'west'], _RESULT_KEY: output})
        for output in ('east', 'west', 'north')
    )

    question = session.select_question(observations)

    assert question is not None
    assert question.observation == observations[1]
    assert tuple(
        evaluation.verdict
        for entry in session.evaluated_observations
        for evaluation in entry.evaluations
        if evaluation.candidate_id == any_item.candidate_id
    ) == (Verdict.P, Verdict.P, Verdict.F)

    session.apply_answer(question.question_id, ClarificationAnswer.ACCEPT)

    assert session.active_candidates == (any_item,)
    assert (session.property_spec.status, session.approvals) == (
        PropertyStatus.OPEN,
        (),
    )


@SVCs(
    'invariant-clarification:SVC_CORE_0001',
    'invariant-clarification:SVC_CORE_0002',
    'invariant-clarification:SVC_CORE_APP_0002',
    'invariant-clarification:SVC_CORE_APP_0002.2',
)
def test_neutral_verdicts_do_not_make_a_split() -> None:
    """Keep the property open when P and F occur only on separate observations."""
    candidates = (make_candidates()[0], *_neutral_candidates())
    session = make_session(make_property(), candidates)
    observations = tuple(map(_partial_observation, make_observations()))

    assert session.select_question(observations) is None

    passing, failing = session.evaluated_observations
    assert (passing.score, failing.score) == (0, 0)
    assert {entry.verdict for entry in passing.evaluations} == {
        Verdict.P,
        *_NEUTRAL_VERDICTS,
    }
    assert {entry.verdict for entry in failing.evaluations} == {
        Verdict.F,
        *_NEUTRAL_VERDICTS,
    }
    assert (
        session.current_question,
        session.property_spec.status,
        session.active_candidates,
    ) == (None, PropertyStatus.OPEN, candidates)


@pytest.mark.parametrize(
    ('answer', 'excluded', 'survivor'),
    [
        (ClarificationAnswer.ACCEPT, _REMOVE_REPEATED, _KEEP_COPY),
        (ClarificationAnswer.REJECT, _KEEP_COPY, _REMOVE_REPEATED),
    ],
)
@SVCs(
    'invariant-clarification:SVC_CORE_0001',
    'invariant-clarification:SVC_CORE_0003',
    'invariant-clarification:SVC_CORE_APP_0002.3',
)
def test_definite_answers_keep_neutral_candidates(
    answer: ClarificationAnswer,
    excluded: str,
    survivor: str,
) -> None:
    """With a real P/F split, remove only the contradictory candidate."""
    candidates = (*make_candidates(), *_neutral_candidates())
    session = make_session(make_property(), candidates)
    question = session.select_question((_partial_observation(make_observations()[0]),))

    assert question is not None
    assert {entry.candidate_id: entry.verdict for entry in question.evaluations} == {
        _KEEP_COPY: Verdict.P,
        _REMOVE_REPEATED: Verdict.F,
        'incomplete': Verdict.U,
        'out-of-scope': Verdict.NA,
        'execution-error': Verdict.ERROR,
    }

    decision = session.apply_answer(question.question_id, answer)

    assert decision.excluded_candidate_ids == (excluded,)
    assert {candidate.candidate_id for candidate in session.active_candidates} == {
        survivor,
        'incomplete',
        'out-of-scope',
        'execution-error',
    }


def _partial_observation(observation: Observation) -> Observation:
    """Observe the list contents, but not the original indices of each item."""
    return Observation.from_value(
        {
            _INPUT_KEY: {'values': observation.value[_INPUT_KEY]},
            _RESULT_KEY: observation.value[_RESULT_KEY],
        },
    )


def _neutral_candidates() -> tuple[OracleCandidate, ...]:
    """Generate U, NA, and ERROR by evaluating distinct CEL stages."""
    return (
        replace(
            make_candidate(
                'incomplete', 'Keep the earliest index', 'input.indices[0] == 0'
            ),
            sufficiency_expression='has(input.indices)',
        ),
        replace(
            make_candidate(
                'out-of-scope', 'Only process empty lists', 'size(result) == 0'
            ),
            applicability_expression='size(input.values) == 0',
        ),
        make_candidate(
            'execution-error',
            'Read a flag from the result',
            'result.flag == true',
        ),
    )
