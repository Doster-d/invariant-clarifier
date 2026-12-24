"""Textual participant interface for a task-derived mode-D session."""

from __future__ import annotations

from typing import ClassVar

from textual import app, binding, containers
from textual.widgets import Button, Footer, Header, Input, Static

from invariant_clarification.domain.enums import ClarificationAnswer
from invariant_clarification.live.provider import ProviderError
from invariant_clarification.live.session import LiveExperimentSession
from invariant_clarification.live.task import LiveSessionError

_ACTIONS: tuple[tuple[str, ClarificationAnswer], ...] = (
    ('accept', ClarificationAnswer.ACCEPT),
    ('reject', ClarificationAnswer.REJECT),
    ('defer', ClarificationAnswer.DEFER),
    ('propose', ClarificationAnswer.PROPOSE),
)


class LiveExperimentApp(app.App[None]):  # noqa: WPS214
    """Display one live task and submit only participant-entered text."""

    CSS = """  # noqa: WPS115
    #task, #card, #question, #decisions, #errors { padding: 1; }
    #answer { margin: 1; }
    #actions { height: 3; }
    """
    BINDINGS: ClassVar[list[binding.BindingType]] = [  # noqa: WPS115
        ('a', 'accept', 'Accept'),
        ('r', 'reject', 'Reject'),
        ('d', 'defer', 'Defer'),
        ('p', 'propose', 'Propose'),
        ('q', 'quit', 'Quit'),
    ]

    def __init__(self, runner: LiveExperimentSession) -> None:
        """Create the TUI around an already-started durable session."""
        super().__init__()
        self._runner = runner

    def compose(self) -> app.ComposeResult:  # noqa: WPS213
        """Compose task, question, answer, and decision panels."""
        yield Header(show_clock=False)
        yield Static(id='task', markup=False)
        yield Static(id='card', markup=False)
        yield Static(id='question', markup=False)
        yield Input(placeholder='Participant answer or proposal', id='answer')
        with containers.Horizontal(id='actions'):
            for button_id, _answer in _ACTIONS:
                yield Button(button_id.capitalize(), id=button_id)
        yield Static(id='decisions', markup=False)
        yield Static(id='errors', markup=False)
        yield Footer()

    def on_mount(self) -> None:
        """Render the persisted state without generating a human answer."""
        self._render()

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        """Submit the selected button action."""
        selected = dict(_ACTIONS).get(event.button.id or '')
        if selected is not None:
            await self._submit(selected)

    async def action_accept(self) -> None:
        """Submit an accept action from the keyboard."""
        await self._submit(ClarificationAnswer.ACCEPT)

    async def action_reject(self) -> None:
        """Submit a reject action from the keyboard."""
        await self._submit(ClarificationAnswer.REJECT)

    async def action_defer(self) -> None:
        """Submit a defer action from the keyboard."""
        await self._submit(ClarificationAnswer.DEFER)

    async def action_propose(self) -> None:
        """Submit a proposal action from the keyboard."""
        await self._submit(ClarificationAnswer.PROPOSE)

    async def _submit(self, selected: ClarificationAnswer) -> None:
        text = self.query_one('#answer', Input).value
        try:
            if selected is ClarificationAnswer.PROPOSE:
                self._runner.propose(text)
            else:
                self._runner.answer(selected, text)
        except (LiveSessionError, ProviderError, ValueError) as error:
            self.query_one('#errors', Static).update(f'Error: {error}')
            return
        self.query_one('#answer', Input).value = ''
        self.query_one('#errors', Static).update('')
        self._render()

    def _render(self) -> None:  # noqa: WPS210
        state = self._runner.state
        task_name = state.task.task_id
        task_details = (
            f'Task: {task_name} (mode {state.mode}, strategy {state.strategy})'
        )
        card_path = state.task.developer_card
        question = state.session.current_question
        question_details = (
            'Question: resolved'
            if question is None
            else f'Question: {question.observation.to_dict()}'  # noqa: WPS237
        )
        self.query_one('#task', Static).update(task_details)
        self.query_one('#card', Static).update(f'Developer card: {card_path}')
        self.query_one('#question', Static).update(question_details)
        decisions = (
            ', '.join(
                f'{decision.answer}: {decision.basis}'
                for decision in state.session.decisions
            )
            or 'none'
        )
        self.query_one('#decisions', Static).update(f'Decisions: {decisions}')
