"""Validate decision context and candidate provenance when restoring sessions."""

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

from invariant_clarification import (
    CandidateStatus,
    ClarificationAnswer,
    ClarificationSession,
)


@SVCs('invariant-clarification:SVC_CORE_0005')
def test_restore_approval_at_revision_three() -> None:
    """Restore an approval based on candidates bound to revision two, not one."""
    property_spec = replace(make_property(), revision=2)
    session = make_session(
        property_spec,
        tuple(
            replace(candidate, property_revision=property_spec.revision)
            for candidate in make_candidates()
        ),
    )
    question_id = question_for(session).question_id
    session.apply_answer(question_id, ClarificationAnswer.ACCEPT)
    approval = session.approve_rule(
        candidate_id=session.active_candidates[0].candidate_id,
        scope=property_spec.scope,
        source='reviewer',
        basis='accepted observation',
        question_id=question_id,
    )

    restored = ClarificationSession.from_dict(session.to_dict())

    assert restored.approvals == (approval,)


@SVCs('invariant-clarification:SVC_CORE_0005')
def test_restore_checks_context_after_defer() -> None:
    """An absent legacy context cannot excuse an unrelated modern context."""
    session = make_session(make_property(), make_candidates())
    question_id = question_for(session).question_id
    deferred = session.apply_answer(question_id, ClarificationAnswer.DEFER)
    foreign = replace(
        session.apply_answer(question_id, ClarificationAnswer.ACCEPT),
        property_spec=replace(session.property_spec, scope='sorted lists'),
    )
    snapshot = {
        **session.to_dict(),
        'decisions': [
            replace(deferred, property_spec=None).to_dict(),
            foreign.to_dict(),
        ],
    }

    with pytest.raises(ValueError, match='decision property'):
        ClarificationSession.from_dict(snapshot)


@SVCs('invariant-clarification:SVC_CORE_0005')
def test_restore_rejects_unexplained_exclusion() -> None:
    """A current proposal cannot become excluded without a recorded reason."""
    session = make_session(make_property(), make_candidates())
    question_id = question_for(session).question_id
    proposed = make_candidate('C3', 'Allow either list', 'true')
    session.apply_answer(
        question_id, ClarificationAnswer.PROPOSE, proposed_candidate=proposed
    )
    snapshot = {
        **session.to_dict(),
        'candidates': [
            *(candidate.to_dict() for candidate in session.candidates[:-1]),
            proposed.with_status(CandidateStatus.EXCLUDED).to_dict(),
        ],
    }

    with pytest.raises(ValueError, match='active candidate'):
        ClarificationSession.from_dict(snapshot)
