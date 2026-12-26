"""Verify the real provider boundary without contacting a remote service."""

# flake8: noqa: WPS110, WPS118, WPS202, WPS226, WPS243, WPS324, WPS432
from __future__ import annotations

import json
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from typing import ClassVar

import pytest

from invariant_clarification.live import provider as provider_module
from invariant_clarification.live.provider import (
    OmpProvider,
    OpenAICompatibleProvider,
    ProviderConfigurationError,
    ProviderError,
)

_TOTAL_TOKENS = 12


class _Handler(BaseHTTPRequestHandler):
    body: ClassVar[dict[str, object] | None] = None
    response: ClassVar[bytes] = b''

    def do_POST(self) -> None:
        length = int(self.headers['Content-Length'])
        self.__class__.body = json.loads(self.rfile.read(length))
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(self.__class__.response)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


@pytest.fixture
def provider_server() -> Iterator[ThreadingHTTPServer]:
    """Run a local HTTP server for provider requests."""
    server = ThreadingHTTPServer(('127.0.0.1', 0), _Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_provider_requires_explicit_fixed_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject provider startup when required environment is absent."""
    for name in ('IC_LLM_BASE_URL', 'IC_LLM_API_KEY', 'IC_LLM_MODEL'):
        monkeypatch.delenv(name, raising=False)

    with pytest.raises(ProviderConfigurationError, match='IC_LLM_BASE_URL'):
        OpenAICompatibleProvider.from_environment()


def test_provider_sends_json_chat_request_and_records_usage(
    provider_server: ThreadingHTTPServer,
) -> None:
    """Send JSON-mode requests and retain non-sensitive usage metadata."""
    _Handler.response = json.dumps(
        {
            'id': 'completion-1',
            'model': 'local-model',
            'choices': [{'message': {'content': '{"answer": "ok"}'}}],
            'usage': {'prompt_tokens': 7, 'completion_tokens': 5, 'total_tokens': 12},
        }
    ).encode()
    provider = OpenAICompatibleProvider(
        f'http://127.0.0.1:{provider_server.server_port}/v1',
        'secret-not-persisted',
        'local-model',
    )

    completion = provider.complete_json('system prompt', 'user prompt')

    assert completion.content == '{"answer": "ok"}'
    assert completion.request_id == 'completion-1'
    assert completion.total_tokens == _TOTAL_TOKENS
    assert _Handler.body == {
        'model': 'local-model',
        'messages': [
            {'role': 'system', 'content': 'system prompt'},
            {'role': 'user', 'content': 'user prompt'},
        ],
        'response_format': {'type': 'json_object'},
        'temperature': 0,
    }


def test_provider_rejects_malformed_completion(
    provider_server: ThreadingHTTPServer,
) -> None:
    """Reject a provider response that omits completion content."""
    _Handler.response = b'{"choices": []}'
    provider = OpenAICompatibleProvider(
        f'http://127.0.0.1:{provider_server.server_port}',
        'key',
        'model',
    )

    with pytest.raises(ProviderError, match='completion content'):
        provider.complete_json('system', 'user')


def test_provider_maps_invalid_json_to_provider_error(
    provider_server: ThreadingHTTPServer,
) -> None:
    """Map malformed response bytes to the provider error boundary."""
    _Handler.response = b'not-json'
    provider = OpenAICompatibleProvider(
        f'http://127.0.0.1:{provider_server.server_port}',
        'key',
        'model',
    )

    with pytest.raises(ProviderError, match='invalid JSON'):
        provider.complete_json('system', 'user')


def test_provider_rejects_oversized_response(
    provider_server: ThreadingHTTPServer,
) -> None:
    """Reject a response beyond the provider body limit."""
    _Handler.response = b'a' * (4 * 1024 * 1024 + 1)
    provider = OpenAICompatibleProvider(
        f'http://127.0.0.1:{provider_server.server_port}',
        'key',
        'model',
    )

    with pytest.raises(ProviderError, match='too large'):
        provider.complete_json('system', 'user')


def test_omp_provider_parses_final_json_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Run OMP headless and retain its final JSON completion metadata."""
    events = '\n'.join(
        (
            json.dumps({'type': 'session', 'id': 'omp-session'}),
            json.dumps(
                {
                    'type': 'message_end',
                    'message': {
                        'role': 'assistant',
                        'model': 'omp-model',
                        'responseId': 'omp-response',
                        'usage': {'input': 7, 'output': 5, 'totalTokens': 12},
                        'content': [{'type': 'text', 'text': '{"ok": true}'}],
                    },
                }
            ),
        )
    )

    def run(command: list[str], **_kwargs: object) -> object:
        prompt = next(argument for argument in command if argument.startswith('@'))
        assert Path(prompt[1:]).read_text(encoding='utf-8') == 'user prompt'
        assert '--no-tools' in command
        assert '--no-context-files' in command
        return provider_module.subprocess.CompletedProcess(command, 0, events, '')

    monkeypatch.setattr(provider_module.shutil, 'which', lambda _name: '/usr/bin/omp')
    monkeypatch.setattr(provider_module.subprocess, 'run', run)

    completion = OmpProvider(executable='omp').complete_json(
        'system prompt', 'user prompt'
    )

    assert completion.content == '{"ok": true}'
    assert completion.model == 'omp-model'
    assert completion.request_id == 'omp-response'
    assert completion.total_tokens == _TOTAL_TOKENS


def test_omp_provider_rejects_missing_assistant_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject an OMP stream without a final assistant completion."""
    monkeypatch.setattr(provider_module.shutil, 'which', lambda _name: '/usr/bin/omp')
    monkeypatch.setattr(
        provider_module.subprocess,
        'run',
        lambda command, **_kwargs: provider_module.subprocess.CompletedProcess(
            command, 0, '{"type":"notice","message":"no assistant"}\n', ''
        ),
    )

    with pytest.raises(ProviderError, match='no assistant completion'):
        OmpProvider(executable='omp').complete_json('system', 'user')
