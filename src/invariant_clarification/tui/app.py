"""Textual presentation for the duplicate-removal application flow."""
# flake8: noqa: WPS110, WPS115, WPS210, WPS213, WPS214, WPS226, WPS237, WPS336

from collections.abc import Mapping

from reqstool_python_decorators.decorators.decorators import Requirements
from textual.app import App, ComposeResult
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import Button, Footer, Header, Static

from invariant_clarification.service.models import StateResponse
from invariant_clarification.tui.client import VerificationClient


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
        ('q', 'quit', 'Quit'),
    ]

    def __init__(self, client: VerificationClient) -> None:
        """Create the application with an injected API client."""
        super().__init__()
        self._client = client
        self._state: StateResponse | None = None
        self._resolved_question_id: str | None = None
        self._selected_candidate_id: str | None = None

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
        yield Static(id='errors')
        with VerticalScroll():
            yield Static(id='candidates')
            yield Static(id='observations')
            yield Static(id='question')
            yield Static(id='decisions')
            yield Static(id='readiness')
            yield Static(id='artifacts')
        yield Footer()

    async def on_mount(self) -> None:
        """Open the project and load current readiness diagnostics."""
        try:
            self._state = await self._client.open_project()
            self._resolved_question_id = (
                self._state.decisions[-1].question_id if self._state.decisions else None
            )
            self._selected_candidate_id = next(
                (
                    candidate.candidate_id
                    for candidate in self._state.candidates
                    if candidate.status == 'active'
                    and '-proposal-' in candidate.candidate_id
                ),
                None,
            )
            self._render_state()
        except Exception as error:
            self._show_error(error)

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        """Dispatch a button action through the API client."""
        action = event.button.id
        if action in {'accept', 'reject', 'defer'}:
            await self._apply_answer(action)
        elif action == 'propose':
            await self._propose_candidate()
        elif action == 'approve':
            await self._approve_rule()

    async def action_accept(self) -> None:
        """Accept the current observation."""
        await self._apply_answer('accept')

    async def action_reject(self) -> None:
        """Reject the current observation."""
        await self._apply_answer('reject')

    async def action_defer(self) -> None:
        """Defer the current observation."""
        await self._apply_answer('defer')

    async def action_propose(self) -> None:
        """Propose a candidate derived from the active candidate."""
        await self._propose_candidate()

    async def action_approve(self) -> None:
        """Approve the active candidate."""
        await self._approve_rule()

    async def _apply_answer(
        self,
        answer: str,
        proposed_candidate: Mapping[str, object] | None = None,
    ) -> None:
        if self._state is None or self._state.current_question is None:
            return
        self._resolved_question_id = self._state.current_question.question_id
        try:
            self._state = await self._client.apply_answer(
                answer,
                self._state.session_revision,
                proposed_candidate=proposed_candidate,
            )
            self._clear_error()
            self._render_state()
        except Exception as error:
            self._show_error(error)

    async def _propose_candidate(self) -> None:
        if self._state is None or self._state.current_question is None:
            return
        candidate = next(
            (
                candidate
                for candidate in self._state.candidates
                if candidate.status == 'active'
            ),
            None,
        )
        if candidate is None:
            return
        proposal = dict(candidate.model_dump(mode='json'))
        proposal['candidate_id'] = (
            f'{candidate.candidate_id}-proposal-{self._state.session_revision + 1}'
        )
        await self._apply_answer('propose', proposal)
        if self._state is not None and any(
            item.candidate_id == proposal['candidate_id']
            for item in self._state.candidates
        ):
            self._selected_candidate_id = str(proposal['candidate_id'])

    async def _approve_rule(self) -> None:
        if self._state is None or self._resolved_question_id is None:
            return
        if self._selected_candidate_id is None:
            candidate = next(
                (
                    candidate
                    for candidate in self._state.candidates
                    if candidate.status == 'active'
                ),
                None,
            )
        else:
            candidate = next(
                (
                    candidate
                    for candidate in self._state.candidates
                    if candidate.candidate_id == self._selected_candidate_id
                    and candidate.status == 'active'
                ),
                None,
            )
        if candidate is None:
            return
        try:
            self._state = await self._client.approve_rule(
                candidate.candidate_id,
                self._state.session_revision,
                self._resolved_question_id,
            )
            self._clear_error()
            self._render_state()
        except Exception as error:
            self._show_error(error)

    def _render_state(self) -> None:
        if self._state is None:
            return
        candidate_lines = ['Candidates:']
        candidate_lines.extend(
            f'{candidate.candidate_id}: {candidate.interpretation} [{candidate.status}]'
            for candidate in self._state.candidates
        )
        self.query_one('#candidates', Static).update('\n'.join(candidate_lines))

        observation_lines = ['Observations:']
        for evaluated in self._state.evaluated_observations:
            verdicts = ', '.join(
                f'{entry.candidate_id}={entry.verdict}'
                for entry in evaluated.evaluations
            )
            observation_lines.extend(
                (
                    f'Observation: {evaluated.observation.root}',
                    f'Verdicts: {verdicts}',
                ),
            )
        self.query_one('#observations', Static).update(
            '\n'.join(observation_lines),
        )

        question = self._state.current_question
        if question is None:
            question_text = 'Question: resolved'
        else:
            question_text = f'Question: {question.observation.root}'
            question_text += '\nVerdicts: '
            question_text += ', '.join(
                f'{entry.candidate_id}={entry.verdict}'
                for entry in question.evaluations
            )
        self.query_one('#question', Static).update(question_text)

        decisions = (
            ', '.join(decision.answer for decision in self._state.decisions) or 'none'
        )
        self.query_one('#decisions', Static).update(f'Decisions: {decisions}')

        readiness = self._state.readiness
        readiness_text = (
            '\n'.join(
                f'{entry.code}: {entry.message}' for entry in readiness.diagnostics
            )
            or 'none'
        )
        self.query_one('#readiness', Static).update(
            f'Readiness: {"ready" if readiness.ready else "blocked"}\n'
            f'Diagnostics:\n{readiness_text}',
        )

        artifact_lines = [
            f'{result.kind}: {result.status} (revision {result.revision})'
            for result in self._state.artifact_results
        ]
        if self._state.authorization is not None:
            artifact_lines.append(
                'Authorization revision: '
                f'{self._state.authorization.generated_set_revision}',
            )
        approved_rule = next(
            (
                result
                for result in self._state.artifact_results
                if result.kind == 'approved_rule'
            ),
            None,
        )
        if approved_rule is not None:
            artifact_lines.append(
                f'Approved rule revision: {approved_rule.revision}',
            )
        self.query_one('#artifacts', Static).update(
            'Artifacts:\n' + '\n'.join(artifact_lines or ['none']),
        )

    def _show_error(self, error: Exception) -> None:
        self.query_one('#errors', Static).update(f'Error: {error}')

    def _clear_error(self) -> None:
        self.query_one('#errors', Static).update('')
