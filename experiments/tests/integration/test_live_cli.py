"""Verify the explicit live experiment CLI boundary."""

# flake8: noqa: WPS118, WPS226, WPS243, WPS324, WPS430, WPS432
from __future__ import annotations

import json
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from typing import ClassVar, cast

import pytest

from invariant_clarification.live.app import LiveClarificationApp
from invariant_clarification_experiments import cli as research_cli
from invariant_clarification_experiments.live import LiveExperimentSession

_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE = _ROOT / 'tests' / 'fixtures' / 'experiment_task'


class _ProviderHandler(BaseHTTPRequestHandler):
    response: ClassVar[bytes] = b''

    def do_POST(self) -> None:
        length = int(self.headers['Content-Length'])
        self.rfile.read(length)
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(self.__class__.response)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


@pytest.fixture
def provider_server() -> Iterator[ThreadingHTTPServer]:
    """Run a local provider server for the CLI integration test."""
    seed = {
        'property': {
            'property_id': 'cli-property',
            'revision': 1,
            'description': 'The result follows the selected rule.',
            'scope': 'one synthetic operation',
            'required_data': ['input', 'result'],
        },
        'candidates': [
            {
                'candidate_id': 'yes',
                'interpretation': 'Accept true results.',
                'property_revision': 1,
                'scope': 'one synthetic operation',
                'required_data': ['input', 'result'],
                'applicability_expression': 'true',
                'sufficiency_expression': 'true',
                'predicate_expression': 'result == true',
            },
            {
                'candidate_id': 'no',
                'interpretation': 'Accept false results.',
                'property_revision': 1,
                'scope': 'one synthetic operation',
                'required_data': ['input', 'result'],
                'applicability_expression': 'true',
                'sufficiency_expression': 'true',
                'predicate_expression': 'result == false',
            },
        ],
        'observations': [
            {'input': {'case': 1}, 'result': True},
            {'input': {'case': 2}, 'result': False},
        ],
    }
    _ProviderHandler.response = json.dumps(
        {
            'id': 'cli-completion',
            'model': 'cli-model',
            'choices': [{'message': {'content': json.dumps(seed)}}],
            'usage': {'prompt_tokens': 1, 'completion_tokens': 1, 'total_tokens': 2},
        }
    ).encode()
    server = ThreadingHTTPServer(('127.0.0.1', 0), _ProviderHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_live_cli_rejects_missing_provider_without_creating_state(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Reject missing provider configuration before creating state."""
    for name in ('IC_LLM_BASE_URL', 'IC_LLM_API_KEY', 'IC_LLM_MODEL'):
        monkeypatch.delenv(name, raising=False)
    database = tmp_path / 'session.sqlite3'

    with pytest.raises(SystemExit, match='IC_LLM_BASE_URL'):
        research_cli.main(
            [
                'run',
                '--bundle',
                str(_FIXTURE),
                '--database',
                str(database),
            ]
        )

    assert not database.exists()
    assert not Path(f'{database}.projection').exists()


def test_live_cli_starts_selected_bundle_with_provider(
    monkeypatch: pytest.MonkeyPatch,
    provider_server: ThreadingHTTPServer,
    tmp_path: Path,
) -> None:
    """Start a selected bundle through the explicit experiment command."""
    monkeypatch.setenv(
        'IC_LLM_BASE_URL',
        f'http://127.0.0.1:{provider_server.server_port}/v1',
    )
    monkeypatch.setenv('IC_LLM_API_KEY', 'test-key')
    monkeypatch.setenv('IC_LLM_MODEL', 'cli-model')
    database = tmp_path / 'session.sqlite3'
    observed: list[LiveExperimentSession] = []

    async def run_without_interactive_terminal(
        self: LiveClarificationApp,
    ) -> None:
        observed.append(cast(LiveExperimentSession, self._runner))

    monkeypatch.setattr(
        LiveClarificationApp,
        'run_async',
        run_without_interactive_terminal,
    )

    research_cli.main(
        [
            'run',
            '--bundle',
            str(_FIXTURE),
            '--database',
            str(database),
            '--strategy',
            'D1',
        ]
    )

    assert database.exists()
    assert len(observed) == 1
    runner = observed[0]
    assert runner.state.task.task_id == 'synthetic-001'
    assert runner.state.strategy == 'D1'
    assert runner.state.session.current_question is not None
