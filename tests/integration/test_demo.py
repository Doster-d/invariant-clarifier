"""Verify the reproducible no-LLM duplicate-removal demonstration."""

from reqstool_python_decorators.decorators.decorators import SVCs

from invariant_clarification.demo import duplicate_removal_session
from invariant_clarification.domain.enums import Verdict


@SVCs(
    'invariant-clarification:SVC_CORE_0002',
    'invariant-clarification:SVC_CORE_APP_0002',
    'invariant-clarification:SVC_CORE_APP_0002.2',
)
def test_duplicate_removal_question() -> None:
    """Expose the control scenario through one reproducible Python call."""
    session, question = duplicate_removal_session()

    assert session.project_id == 'kt-02-control-scenario'
    assert question.observation.value['result'] == [1, 3]
    assert question.score == 1
    verdicts = sorted(
        (entry.candidate_id, entry.verdict.value) for entry in question.evaluations
    )
    assert verdicts == [('C1', Verdict.F.value), ('C2', Verdict.P.value)]
    assert (question.open, session.current_question) == (True, question)
