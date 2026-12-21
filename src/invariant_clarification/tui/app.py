"""Textual presentation for the duplicate-removal application flow."""
# flake8: noqa: WPS110, WPS115, WPS210, WPS213, WPS214, WPS226, WPS237, WPS336

from collections.abc import Awaitable, Callable, Mapping
from types import MappingProxyType

from reqstool_python_decorators.decorators.decorators import Requirements
from textual.app import App, ComposeResult
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import Button, Footer, Header, Static

from invariant_clarification.domain.enums import (
    CandidateStatus,
    ClarificationAnswer,
    PropertyStatus,
)
from invariant_clarification.domain.errors import RevisionConflictError
from invariant_clarification.service.models import (
    ApprovedRuleResponse,
    AuthorizationResponse,
    EvaluatedObservationResponse,
    EvaluationResponse,
    QuestionResponse,
    StateResponse,
)
from invariant_clarification.tui._client_calls import VerificationRejectedError
from invariant_clarification.tui.client import VerificationClient

_STALE_ACTION_NOTICE = 'Action not applied. Review the refreshed state before retrying.'
_ANSWERS_BY_BUTTON = MappingProxyType(
    {answer.value: answer for answer in ClarificationAnswer}
)
_SESSION_PANELS = (
    'Candidates',
    'Observations',
    'Question',
    'Decisions',
    'Readiness',
    'Artifacts',
)


def _approval_candidate_id(state: StateResponse) -> str | None:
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


def _verdicts_text(evaluations: list[EvaluationResponse]) -> str:
    return ', '.join(f'{entry.candidate_id}={entry.verdict}' for entry in evaluations)


def _observations_text(observations: list[EvaluatedObservationResponse]) -> str:
    lines = ['Observations:']
    for evaluated in observations:
        lines.extend(
            (
                f'Observation: {evaluated.observation.root}',
                f'Verdicts: {_verdicts_text(evaluated.evaluations)}',
            ),
        )
    return '\n'.join(lines)


def _question_text(question: QuestionResponse | None) -> str:
    if question is None:
        return 'Question: resolved'
    return (
        f'Question: {question.observation.root}\n'
        f'Verdicts: {_verdicts_text(question.evaluations)}'
    )


def _artifacts_text(state: StateResponse) -> str:
    lines = []
    approved_revision = None
    for result in state.artifact_results:
        artifact = result.artifact
        is_authorization = result.kind == 'g2_authorization'
        label = 'Implementation authorization' if is_authorization else result.kind
        mode = (
            f'evidence mode: {artifact.evidence_mode}, '
            if is_authorization and isinstance(artifact, AuthorizationResponse)
            else ''
        )
        lines.append(
            f'{label}: {result.status} ({mode}artifact revision {result.revision})',
        )
        if approved_revision is None and isinstance(artifact, ApprovedRuleResponse):
            approved_revision = artifact.property_revision
    if state.authorization is not None:
        lines.append(
            f'Authorization revision: {state.authorization.generated_set_revision}',
        )
    if approved_revision is not None:
        lines.append(f'Approved rule revision: {approved_revision}')
    return 'Artifacts:\n' + '\n'.join(lines or ['none'])


class DuplicateRemovalApp(App[None]):
    """Display and operate one duplicate-removal clarification session."""

    CSS = """
    Screen { layout: vertical; }
    #candidates, #observations, #question, #decisions, #readiness, #artifacts {
        height: auto;
        padding: 1;
    }
    #actions { height: auto; align: center middle; }
    #actions Button { margin: 0 1; }
    """

    BINDINGS = [  # noqa: RUF012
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
        self._state: StateResponse | None = None

    @Requirements('invariant-clarification:CORE_APP_0004.3')
    def compose(self) -> ComposeResult:
        """Compose the state panels and action buttons."""
        yield Header(show_clock=False)
        with Horizontal(id='actions'):
            yield Button('Accept', id='accept', variant='success')
            yield Button('Reject', id='reject', variant='error')
            yield Button('Defer', id='defer')
            yield Button('Propose', id='propose')
            yield Button('Approve', id='approve', variant='primary')
        yield Static(id='errors', markup=False)
        with VerticalScroll():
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
            await self._propose_candidate()
        elif answer is not None:
            await self._apply_answer(answer)
        elif action == 'approve':
            await self._approve_rule()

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
        await self._propose_candidate()

    async def action_approve(self) -> None:
        """Approve the recorded proposal or unambiguous active candidate."""
        await self._approve_rule()

    async def action_refresh(self) -> None:
        """Reopen the current session to load its latest durable state."""
        await self._reload_state()

    async def _reload_state(self, notice: str = '') -> None:
        try:
            state = await self._client.open_project(*self._binding)
            if not self._binding:
                self._binding = (state.project_id, state.session_id)
            self._state = state
            self._render_state()
        except Exception as error:
            self._state = None
            self._render_state()
            self._show_error(error)
        else:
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

    async def _propose_candidate(self) -> None:
        if self._state is None or self._state.current_question is None:
            return
        candidate = next(
            (
                candidate
                for candidate in self._state.candidates
                if candidate.status is CandidateStatus.ACTIVE
            ),
            None,
        )
        if candidate is None:
            return
        proposal = candidate.model_dump(mode='json')
        proposal['candidate_id'] = (
            f'{candidate.candidate_id}-proposal-{self._state.session_revision + 1}'
        )
        await self._apply_answer(ClarificationAnswer.PROPOSE, proposal)

    async def _approve_rule(self) -> None:
        state = self._state
        if state is None or state.current_question is not None or not state.decisions:
            return
        if state.property_spec.status is PropertyStatus.APPROVED:
            return
        candidate_id = _approval_candidate_id(state)
        if candidate_id is None:
            self._show_error(
                VerificationRejectedError(
                    'Cannot identify a candidate for approval. Use MCP to select a '
                    'candidate explicitly.',
                ),
            )
            return
        await self._run_mutation(
            self._client.approve_rule,
            candidate_id,
            state.session_revision,
            state.decisions[-1].question_id,
        )

    async def _run_mutation[**Args](
        self,
        operation: Callable[Args, Awaitable[StateResponse]],
        *args: Args.args,
        **kwargs: Args.kwargs,
    ) -> None:
        try:
            self._state = await operation(*args, **kwargs)
            self.query_one('#errors', Static).update('')
            self._render_state()
        except RevisionConflictError:
            await self._reload_state(_STALE_ACTION_NOTICE)
        except Exception as error:
            self._show_error(error)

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

        self.query_one('#question', Static).update(
            _question_text(state.current_question),
        )

        decisions = ', '.join(decision.answer for decision in state.decisions) or 'none'
        self.query_one('#decisions', Static).update(f'Decisions: {decisions}')

        readiness = state.readiness
        readiness_text = (
            '\n'.join(
                'Implementation is not authorized yet.'
                if entry.code == 'g2_not_authorized'
                else f'{entry.code}: {entry.message}'
                for entry in readiness.diagnostics
            )
            or 'none'
        )
        self.query_one('#readiness', Static).update(
            f'Readiness: {"ready" if readiness.ready else "blocked"}'
            f' (evidence mode: {readiness.evidence_mode})\n'
            f'Diagnostics:\n{readiness_text}',
        )

        self.query_one('#artifacts', Static).update(_artifacts_text(state))

    def _show_error(self, error: Exception) -> None:
        self.query_one('#errors', Static).update(f'Error: {error}')
