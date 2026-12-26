"""Verify the task-independent application live runtime."""
# flake8: noqa: WPS110, WPS118, WPS204, WPS210, WPS219, WPS226

from __future__ import annotations

import json
from pathlib import Path

from invariant_clarification import ClarificationAnswer
from invariant_clarification.live import (
    ClarificationContext,
    Completion,
    LiveSession,
)


class _Provider:
    """Return one deterministic clarification seed for the application runtime."""

    base_url: str = 'http://provider.example/v1'
    model: str = 'application-test-model'

    def __init__(self) -> None:
        self.prompts: list[tuple[str, str]] = []

    def complete_json(self, system: str, user: str) -> Completion:
        self.prompts.append((system, user))
        content = json.dumps(
            {
                'property': {
                    'property_id': 'application-property',
                    'revision': 1,
                    'description': 'The result reports whether the input is accepted.',
                    'scope': 'one application call',
                    'required_data': ['input', 'result'],
                },
                'candidates': [
                    {
                        'candidate_id': 'accepts',
                        'interpretation': 'True means the input is accepted.',
                        'property_revision': 1,
                        'scope': 'one application call',
                        'required_data': ['input', 'result'],
                        'applicability_expression': 'true',
                        'sufficiency_expression': 'true',
                        'predicate_expression': 'result == true',
                    },
                    {
                        'candidate_id': 'rejects',
                        'interpretation': 'False means the input is rejected.',
                        'property_revision': 1,
                        'scope': 'one application call',
                        'required_data': ['input', 'result'],
                        'applicability_expression': 'true',
                        'sufficiency_expression': 'true',
                        'predicate_expression': 'result == false',
                    },
                ],
                'observations': [
                    {'input': {'value': 1}, 'result': True},
                    {'input': {'value': 2}, 'result': False},
                ],
            }
        )
        return Completion(
            content=content,
            model=self.model,
            request_id=f'request-{len(self.prompts)}',
            prompt_tokens=1,
            completion_tokens=1,
            total_tokens=2,
        )


def test_generic_live_session_starts_and_resumes_without_research_bundle(
    tmp_path: Path,
) -> None:
    """Keep the application runtime usable with only a generic context."""
    context = ClarificationContext(
        'application-context',
        'Synthetic application context.',
    )
    database = tmp_path / 'session.sqlite3'
    provider = _Provider()

    runner = LiveSession.start(context, provider, database)
    assert runner.state.context == context
    assert runner.state.session.current_question is not None

    deferred = runner.answer(
        ClarificationAnswer.DEFER,
        'The participant needs more context before deciding.',
    )
    restored = LiveSession.resume(
        database,
        runner.session_id,
        _Provider(),
        context=context,
    )

    assert restored.state.context == context
    assert restored.state.session.revision == deferred.session.revision
    assert restored.state.session.decisions[-1].basis == (
        'The participant needs more context before deciding.'
    )
