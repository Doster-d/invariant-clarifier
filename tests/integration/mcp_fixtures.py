"""Prepare approved demo evidence through the verification client contract."""

from invariant_clarification.service.models import StateResponse
from invariant_clarification.tui import VerificationClient


def prepared_check(approved: StateResponse) -> dict[str, object]:
    """Build passing demo evidence from the current verification trace."""
    requirement = approved.verification_set.requirement_revision
    return {
        'check_id': 'check-1',
        'change_id': 'change-1',
        'scope': requirement.scope,
        'requirement_id': requirement.requirement_id,
        'revision': requirement.revision,
        'svc_ids': requirement.svc_ids,
        'passed': True,
    }


async def approve_over_client(client: VerificationClient) -> StateResponse:
    """Resolve the observation and approve the duplicate-removal rule."""
    opened = await client.open_project()
    assert opened.current_question is not None
    answered = await client.apply_answer('accept', opened.session_revision)
    return await client.approve_rule(
        'C2',
        answered.session_revision,
        opened.current_question.question_id,
    )
