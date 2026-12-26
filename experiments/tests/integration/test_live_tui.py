"""Exercise the participant-facing live Textual application."""

# flake8: noqa: WPS118, WPS219, WPS430
from __future__ import annotations

import asyncio
from pathlib import Path

from textual.widgets import Input

from invariant_clarification.domain.enums import ClarificationAnswer
from invariant_clarification.live import LiveClarificationApp
from invariant_clarification_experiments.live import LiveExperimentSession, prepare_task

from ..support import Provider as _Provider

_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE = _ROOT / 'tests' / 'fixtures' / 'experiment_task'


def test_live_tui_records_typed_human_answer_and_renders_task(
    tmp_path: Path,
) -> None:
    """Render the task and persist typed participant text."""
    task = prepare_task(_FIXTURE, tmp_path / 'projections')
    runner = LiveExperimentSession.start(
        task,
        _Provider(),
        tmp_path / 'session.sqlite3',
        mode='D',
    )

    async def exercise() -> None:
        app = LiveClarificationApp(runner)
        async with app.run_test() as pilot:
            assert 'synthetic-001' in str(app.query_one('#task').render())
            assert 'Synthetic input context.' not in str(
                app.query_one('#card').render()
            )
            app.query_one('#answer', Input).value = 'Use the participant-provided rule.'
            app.set_focus(None)
            await pilot.press('p')
            await pilot.pause()
            assert str(app.query_one('#errors').render()) == '', str(
                app.query_one('#errors').render()
            )
            assert (
                runner.state.session.decisions[-1].answer is ClarificationAnswer.PROPOSE
            )
            assert (
                runner.state.session.decisions[-1].basis
                == 'Use the participant-provided rule.'
            )

    asyncio.run(exercise())
