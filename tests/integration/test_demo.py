"""Verify the reproducible no-LLM duplicate-removal demonstration."""

from reqstool_python_decorators.decorators.decorators import SVCs

from invariant_clarification.demo import duplicate_removal_session

EXPECTED_CANDIDATES = 2


@SVCs('invariant-clarification:SVC_CORE_0002')
def test_duplicate_removal_question() -> None:
    """Expose the control scenario through one reproducible Python call."""
    session, question = duplicate_removal_session()

    assert session.project_id == 'kt-02-control-scenario'
    assert question.score == 1
    assert len(question.evaluations) == EXPECTED_CANDIDATES
