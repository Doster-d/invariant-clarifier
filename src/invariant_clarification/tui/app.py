"""Textual presentation for the duplicate-removal application flow."""

from collections.abc import Awaitable, Callable, Mapping
from types import MappingProxyType
from typing import ClassVar, Literal

from fastmcp.exceptions import McpError, ToolError
from reqstool_python_decorators.decorators.decorators import Requirements
from textual import app, binding, containers
from textual.widgets import Button, Footer, Header, Static

from invariant_clarification.domain.enums import (
    CandidateStatus,
    ClarificationAnswer,
    PropertyStatus,
)
from invariant_clarification.domain.errors import (
    PersistenceConflictError,
    RevisionConflictError,
)
from invariant_clarification.service import models
from invariant_clarification.tui._client_calls import (
    VerificationRejectedError,
    VerificationResponseError,
    VerificationToolError,
)
from invariant_clarification.tui.client import VerificationClient

_STALE_ACTION_NOTICE = 'Action not applied. Review the refreshed state before retrying.'
_ANSWERS_BY_BUTTON = MappingProxyType(
    {answer.value: answer for answer in ClarificationAnswer}
)
type _ButtonTone = Literal['success', 'error', 'default', 'primary']
_ACTION_BUTTONS: tuple[tuple[str, _ButtonTone], ...] = (
    ('accept', 'success'),
    ('reject', 'error'),
    ('defer', 'default'),
    ('propose', 'default'),
    ('approve', 'primary'),
)
_OPERATION_FAILURES = (
    PersistenceConflictError,
    VerificationRejectedError,
    VerificationResponseError,
    VerificationToolError,
    ToolError,
    McpError,
)
_SESSION_PANELS = (
    'Candidates',
    'Observations',
    'Question',
    'Decisions',
    'Readiness',
    'Artifacts',
)
_APP_CSS = """
Screen { layout: vertical; }
#candidates, #observations, #question, #decisions, #readiness, #artifacts {
    height: auto;
    padding: 1;
}
#actions { height: auto; align: center middle; }
#actions Button { margin: 0 1; }
"""


def _approval_candidate_id(state: models.StateResponse) -> str | None:
    proposal = next(
        (
            decision
            for decision in reversed(state.decisions)
            if decision.answer == ClarificationAnswer.PROPOSE
        ),
        None,
    )
    active_ids = (
        candidate.candidate_id
        for candidate in state.candidates
        if candidate.status is CandidateStatus.ACTIVE
    )
    if proposal is not None:
        return next(
            (entry for entry in active_ids if entry == proposal.proposed_candidate_id),
            None,
        )
    only_active = next(active_ids, None)
    return only_active if next(active_ids, None) is None else None


def _observation_text(
    label: str,
    evaluated: models.EvaluatedObservationResponse | models.QuestionResponse,
) -> str:
    observation = evaluated.observation.root
    verdicts = ', '.join(
        f'{entry.candidate_id}={entry.verdict}' for entry in evaluated.evaluations
    )
    return f'{label}: {observation}\nVerdicts: {verdicts}'


def _observations_text(observations: list[models.EvaluatedObservationResponse]) -> str:
    lines = ['Observations:']
    lines.extend(
        _observation_text('Observation', evaluated) for evaluated in observations
    )
    return '\n'.join(lines)


def _artifact_line(entry: models.ArtifactResultResponse) -> str:
    label = entry.kind
    revision = f'artifact revision {entry.revision}'
    if entry.kind == 'g2_authorization':
        label = 'Implementation authorization'
        artifact = entry.artifact
        if isinstance(artifact, models.AuthorizationResponse):
            revision = f'evidence mode: {artifact.evidence_mode}, {revision}'
    return f'{label}: {entry.status} ({revision})'


def _artifacts_text(state: models.StateResponse) -> str:
    authorization = state.authorization
    if not state.artifact_results and authorization is None:
        return 'Artifacts:\nnone'
    lines = ['Artifacts:']
    approved_revision = None
    for entry in state.artifact_results:
        lines.append(_artifact_line(entry))
        artifact = entry.artifact
        if approved_revision is None and isinstance(
            artifact, models.ApprovedRuleResponse
        ):
            approved_revision = artifact.property_revision
    if authorization is not None:
        lines.append(f'Authorization revision: {authorization.generated_set_revision}')
    if approved_revision is not None:
        lines.append(f'Approved rule revision: {approved_revision}')
    return '\n'.join(lines)


def _readiness_text(readiness: models.ReadinessResponse) -> str:
    status = 'ready' if readiness.ready else 'blocked'
    lines = []
    for entry in readiness.diagnostics:
        if entry.code == 'g2_not_authorized':
            lines.append('Implementation is not authorized yet.')
        else:
            lines.append(f'{entry.code}: {entry.message}')
    diagnostics = '\n'.join(lines) or 'none'
    return (
        f'Readiness: {status} (evidence mode: {readiness.evidence_mode})\n'
        f'Diagnostics:\n{diagnostics}'
    )


# Textual dispatches lifecycle, button and action callbacks as App methods.
class DuplicateRemovalApp(app.App[None]):  # noqa: WPS214
    """Display and operate one duplicate-removal clarification session."""

    # Textual reads these two uppercase attributes from the App class.
    CSS = _APP_CSS  # noqa: WPS115

    BINDINGS: ClassVar[list[binding.BindingType]] = [  # noqa: WPS115
        ('a', 'accept', 'Accept'),
        ('r', 'reject', 'Reject'),
        ('d', 'defer', 'Defer'),
        ('n', 'propose', 'Propose'),
        ('p', 'approve', 'Approve'),
        ('f5', 'refresh', 'Refresh'),
        ('q', 'quit', 'Quit'),
    ]

    def __init__(self, client: VerificationClient) -> None:
        """Create the application with an injected API client."""
        super().__init__()
        self._client = client
        self._binding: tuple[str, str] | tuple[()] = ()
        self._state: models.StateResponse | None = None

    @Requirements('invariant-clarification:CORE_APP_0004.3')
    def compose(self) -> app.ComposeResult:
        """Compose the state panels and action buttons."""
        yield Header(show_clock=False)
        with containers.Horizontal(id='actions'):
            for button_id, variant in _ACTION_BUTTONS:
                yield Button(button_id.capitalize(), id=button_id, variant=variant)
        yield Static(id='errors', markup=False)
        with containers.VerticalScroll():
            for label in _SESSION_PANELS:
                yield Static(id=label.lower(), markup=False)
        yield Footer()

    async def on_mount(self) -> None:
        """Open the project and load current readiness diagnostics."""
        await self._reload_state()

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        """Dispatch a button action through the API client."""
        action = event.button.id
        answer = _ANSWERS_BY_BUTTON.get(action or '')
        if answer is ClarificationAnswer.PROPOSE:
            await self.action_propose()
        elif answer is not None:
            await self._apply_answer(answer)
        elif action == 'approve':
            await self.action_approve()

    async def action_accept(self) -> None:
        """Accept the current observation."""
        await self._apply_answer(ClarificationAnswer.ACCEPT)

    async def action_reject(self) -> None:
        """Reject the current observation."""
        await self._apply_answer(ClarificationAnswer.REJECT)

    async def action_defer(self) -> None:
        """Defer the current observation."""
        await self._apply_answer(ClarificationAnswer.DEFER)

    async def action_propose(self) -> None:
        """Propose a candidate derived from the active candidate."""
        state = self._state
        if state is None or state.current_question is None:
            return
        candidate = next(
            (
                candidate
                for candidate in state.candidates
                if candidate.status is CandidateStatus.ACTIVE
            ),
            None,
        )
        if candidate is None:
            return
        proposal = candidate.model_dump(mode='json')
        revision = state.session_revision + 1
        proposal['candidate_id'] = f'{candidate.candidate_id}-proposal-{revision}'
        await self._apply_answer(ClarificationAnswer.PROPOSE, proposal)

    async def action_approve(self) -> None:
        """Approve the recorded proposal or unambiguous active candidate."""
        state = self._state
        if state is None or state.current_question is not None or not state.decisions:
            return
        if state.property_spec.status is PropertyStatus.APPROVED:
            return
        candidate_id = _approval_candidate_id(state)
        if candidate_id is None:
            self._show_error(
                'Cannot identify a candidate for approval. Use MCP to select a '
                'candidate explicitly.',
            )
            return
        await self._run_mutation(
            self._client.approve_rule,
            candidate_id,
            state.session_revision,
            state.decisions[-1].question_id,
        )

    async def action_refresh(self) -> None:
        """Reopen the current session to load its latest durable state."""
        await self._reload_state()

    async def _reload_state(self, notice: str = '') -> None:
        try:
            state = await self._client.open_project(*self._binding)
        except _OPERATION_FAILURES as error:
            self._invalidate_state(str(error))
            return
        if not self._binding:
            self._binding = (state.project_id, state.session_id)
        self._state = state
        self._render_state()
        self.query_one('#errors', Static).update(notice)

    async def _apply_answer(
        self,
        answer: ClarificationAnswer,
        proposed_candidate: Mapping[str, object] | None = None,
    ) -> None:
        if self._state is None or self._state.current_question is None:
            return
        await self._run_mutation(
            self._client.apply_answer,
            answer,
            self._state.session_revision,
            proposed_candidate=proposed_candidate,
        )

    async def _run_mutation[**Args](
        self,
        operation: Callable[Args, Awaitable[models.StateResponse]],
        *args: Args.args,
        **kwargs: Args.kwargs,
    ) -> None:
        try:
            state = await operation(*args, **kwargs)
        except RevisionConflictError:
            await self._reload_state(_STALE_ACTION_NOTICE)
        except VerificationResponseError as error:
            self._invalidate_state(str(error))
        except _OPERATION_FAILURES as error:
            self._show_error(str(error))
        else:
            self._state = state
            self.query_one('#errors', Static).update('')
            self._render_state()

    def _invalidate_state(self, message: str) -> None:
        self._state = None
        self._render_state()
        self._show_error(message)

    def _render_state(self) -> None:
        state = self._state
        for action in _ANSWERS_BY_BUTTON:
            self.query_one(f'#{action}', Button).disabled = state is None
        self.query_one('#approve', Button).disabled = (
            state is None or state.property_spec.status is PropertyStatus.APPROVED
        )
        if state is None:
            for label in _SESSION_PANELS:
                self.query_one(f'#{label.lower()}', Static).update(
                    f'{label}: unavailable'
                )
            return
        candidate_lines = ['Candidates:']
        candidate_lines.extend(
            f'{candidate.candidate_id}: {candidate.interpretation} [{candidate.status}]'
            for candidate in state.candidates
        )
        self.query_one('#candidates', Static).update('\n'.join(candidate_lines))

        self.query_one('#observations', Static).update(
            _observations_text(state.evaluated_observations),
        )

        if state.current_question is None:
            self.query_one('#question', Static).update('Question: resolved')
        else:
            self.query_one('#question', Static).update(
                _observation_text('Question', state.current_question),
            )

        decisions = ', '.join(decision.answer for decision in state.decisions) or 'none'
        self.query_one('#decisions', Static).update(f'Decisions: {decisions}')

        self.query_one('#readiness', Static).update(_readiness_text(state.readiness))

        self.query_one('#artifacts', Static).update(_artifacts_text(state))

    def _show_error(self, message: str) -> None:
        self.query_one('#errors', Static).update(f'Error: {message}')
