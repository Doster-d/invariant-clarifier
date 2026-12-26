"""Real OpenAI-compatible provider boundary for live experiment sessions."""  # noqa: WPS202

# flake8: noqa: WPS202
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from http.client import HTTPMessage
from pathlib import Path
from typing import IO, Final
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from invariant_clarification.domain.errors import fail
from invariant_clarification.domain.validation import required_string

_BASE_URL = 'IC_LLM_BASE_URL'
_API_KEY = 'IC_LLM_API_KEY'  # pragma: allowlist secret
_MODEL = 'IC_LLM_MODEL'
_DEFAULT_TIMEOUT: Final = 60.0
_CHAT_PATH = '/chat/completions'
_CONTENT_KEY = 'content'
_MISSING_CONTENT = 'provider completion content is missing'
_MODEL_FIELD = 'model'
_MAX_RESPONSE_BYTES = 4 * 1024 * 1024
_OMP_EXECUTABLE = 'IC_OMP_BIN'
_OMP_MODEL = 'IC_OMP_MODEL'
_OMP_MAX_TIME = 'IC_OMP_MAX_TIME'
_OMP_MAX_COST = 'IC_OMP_MAX_COST'
_DEFAULT_OMP_TIME = 180
_DEFAULT_OMP_TIMEOUT = 240.0


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(  # noqa: PLR0913, PLR0917
        self,
        req: Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> Request | None:
        _ = (req, fp, newurl)
        return None


class ProviderError(RuntimeError):
    """The configured provider did not return a usable completion."""


class ProviderConfigurationError(ProviderError):
    """The live provider configuration is incomplete or invalid."""


@dataclass(frozen=True, slots=True)
class Completion:
    """One provider response with non-sensitive usage metadata."""

    content: str  # noqa: WPS110
    model: str
    request_id: str | None
    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None
    cost: float | None = None


@dataclass(frozen=True, slots=True)
class OpenAICompatibleProvider:
    """Call a fixed chat-completions endpoint without storing the API key."""

    base_url: str
    api_key: str
    model: str
    timeout: float = _DEFAULT_TIMEOUT

    def __post_init__(self) -> None:
        """Validate the immutable session configuration."""
        _validate_url(self.base_url)
        required_string(self.api_key, 'api_key')
        required_string(self.model, _MODEL_FIELD)
        if self.timeout <= 0:
            fail(ProviderConfigurationError, 'timeout must be positive')

    @classmethod
    def from_environment(cls) -> OpenAICompatibleProvider:
        """Read the fixed provider settings without exposing missing secrets."""
        settings = {
            name: os.environ.get(name, '') for name in (_BASE_URL, _API_KEY, _MODEL)
        }
        for name, setting in settings.items():
            if not setting.strip():
                fail(ProviderConfigurationError, f'{name} is required')
        return cls(settings[_BASE_URL], settings[_API_KEY], settings[_MODEL])

    def complete_json(self, system: str, user: str) -> Completion:
        """Request one JSON-mode completion and return its usage metadata."""
        required_string(system, 'system')
        required_string(user, 'user')
        payload = {
            _MODEL_FIELD: self.model,
            'messages': [
                {'role': 'system', _CONTENT_KEY: system},
                {'role': 'user', _CONTENT_KEY: user},
            ],
            'response_format': {'type': 'json_object'},
            'temperature': 0,
        }
        endpoint = self.base_url.rstrip('/')
        if not endpoint.endswith(_CHAT_PATH):
            endpoint += _CHAT_PATH
        request = Request(  # noqa: S310
            endpoint,
            data=json.dumps(payload).encode('utf-8'),
            headers={
                'Authorization': f'Bearer {self.api_key}',
                'Content-Type': 'application/json',
            },
            method='POST',
        )
        try:
            with build_opener(_NoRedirect()).open(
                request,
                timeout=self.timeout,
            ) as response:
                body = response.read(_MAX_RESPONSE_BYTES + 1)
                if len(body) > _MAX_RESPONSE_BYTES:
                    fail(ProviderError, 'provider response is too large')
                document = json.loads(body)
        except HTTPError as error:
            fail(ProviderError, f'provider HTTP status {error.code}')
        except (json.JSONDecodeError, UnicodeDecodeError):
            fail(ProviderError, 'provider returned invalid JSON')
        except (URLError, TimeoutError, OSError):
            fail(ProviderError, 'provider request failed')
        return _completion(document)


@dataclass(frozen=True, slots=True)
class OmpProvider:
    """Run OMP headless and keep the experiment state in the local session store."""

    executable: str = 'omp'
    model: str | None = None
    max_time: int = _DEFAULT_OMP_TIME
    max_cost: float | None = None
    timeout: float = _DEFAULT_OMP_TIMEOUT

    def __post_init__(self) -> None:
        """Validate OMP availability and bounded execution settings."""
        required_string(self.executable, _OMP_EXECUTABLE)
        if shutil.which(self.executable) is None:
            fail(ProviderConfigurationError, 'omp executable is required')
        if self.max_time <= 0 or self.timeout <= 0:
            fail(ProviderConfigurationError, 'omp timeout must be positive')
        if self.max_cost is not None and self.max_cost <= 0:
            fail(ProviderConfigurationError, 'omp max cost must be positive')

    @classmethod
    def from_environment(cls) -> OmpProvider:
        """Read pinned OMP settings without reading API credentials."""
        executable = os.environ.get(_OMP_EXECUTABLE, 'omp')
        model = os.environ.get(_OMP_MODEL, '').strip()
        if not model:
            fail(ProviderConfigurationError, f'{_OMP_MODEL} is required')
        max_time = _environment_int(_OMP_MAX_TIME, _DEFAULT_OMP_TIME)
        max_cost = _environment_float(_OMP_MAX_COST)
        return cls(executable, model, max_time, max_cost)

    def complete_json(self, system: str, user: str) -> Completion:
        """Run one isolated OMP JSON session and parse its final assistant event."""
        required_string(system, 'system')
        required_string(user, 'user')
        prompt_path = _write_omp_prompt(user)
        try:
            command = self._command(system, prompt_path)
            completed = subprocess.run(  # noqa: S603
                command,
                capture_output=True,
                check=False,
                text=True,
                timeout=self.timeout,
            )
        except subprocess.TimeoutExpired:
            fail(ProviderError, 'omp request timed out')
        except OSError:
            fail(ProviderError, 'omp request failed')
        finally:
            prompt_path.unlink(missing_ok=True)
        if completed.returncode != 0:
            fail(ProviderError, 'omp request failed')
        if (
            len(completed.stdout.encode('utf-8'))
            + len(completed.stderr.encode('utf-8'))
            > _MAX_RESPONSE_BYTES
        ):
            fail(ProviderError, 'omp response is too large')
        return _omp_completion(completed.stdout, self.model or 'omp')

    def _command(self, system: str, prompt_path: Path) -> list[str]:
        command = [
            self.executable,
            '-p',
            '--mode',
            'json',
            '--no-session',
            '--no-tools',
            '--no-context-files',
            '--no-rules',
            '--no-judge',
            '--no-spotlight',
            '--max-time',
            str(self.max_time),
            '--system-prompt',
            system,
            f'@{prompt_path}',
        ]
        if self.model:
            command[1:1] = ['--model', self.model]
        if self.max_cost is not None:
            command[-1:-1] = ['--max-cost', str(self.max_cost)]
        return command


def _write_omp_prompt(user: str) -> Path:
    with tempfile.NamedTemporaryFile(
        mode='w',
        encoding='utf-8',
        prefix='invariant-clarifier-omp-',
        suffix='.prompt',
        delete=False,
    ) as handle:
        handle.write(user)
        return Path(handle.name)


def _omp_completion(output: str, fallback_model: str) -> Completion:
    session_id = None
    completion = None
    for line in output.splitlines():
        event = _omp_event(line)
        if event is None:
            continue
        current_session = event.get('id')
        if event.get('type') == 'session' and isinstance(current_session, str):
            session_id = current_session
        candidate = _omp_assistant_completion(event, fallback_model, session_id)
        if candidate is not None:
            completion = candidate
    if completion is None:
        fail(ProviderError, 'omp returned no assistant completion')
    return completion


def _omp_event(line: str) -> dict[object, object] | None:
    if not line.strip():
        return None
    try:
        event = json.loads(line)
    except json.JSONDecodeError:
        fail(ProviderError, 'omp returned malformed JSON event')
    if not isinstance(event, dict):
        fail(ProviderError, 'omp returned non-object JSON event')
    return event


def _omp_assistant_completion(
    event: dict[object, object],
    fallback_model: str,
    session_id: str | None,
) -> Completion | None:
    if event.get('type') != 'message_end':
        return None
    message = event.get('message')
    if not isinstance(message, dict) or message.get('role') != 'assistant':
        return None
    text = _omp_message_text(message.get('content'))
    if text is None:
        return None
    try:
        json.loads(text)
    except json.JSONDecodeError:
        fail(ProviderError, 'omp returned invalid JSON')
    usage = message.get('usage', {})
    usage = usage if isinstance(usage, dict) else {}
    cost_map = usage.get('cost')
    cost = _usage_float(cost_map, 'total') if isinstance(cost_map, dict) else None
    model = message.get('model')
    model = model if isinstance(model, str) else fallback_model
    request_id = message.get('responseId')
    request_id = request_id if isinstance(request_id, str) else session_id
    return Completion(
        content=text,
        model=model,
        request_id=request_id,
        prompt_tokens=_usage_int(usage, 'input'),
        completion_tokens=_usage_int(usage, 'output'),
        total_tokens=_usage_int(usage, 'totalTokens'),
        cost=cost,
    )


def _omp_message_text(content: object) -> str | None:
    if not isinstance(content, list):
        return None
    text = ''.join(
        part['text']
        for part in content
        if isinstance(part, dict) and isinstance(part.get('text'), str)
    )
    return text or None


def _environment_int(name: str, default: int) -> int:
    value = os.environ.get(name, str(default))
    try:
        return int(value)
    except ValueError:
        fail(ProviderConfigurationError, f'{name} must be an integer')


def _environment_float(name: str) -> float | None:
    value = os.environ.get(name)
    if not value:
        return None
    try:
        return float(value)
    except ValueError:
        fail(ProviderConfigurationError, f'{name} must be a number')


def _validate_url(base_url: str) -> None:
    try:
        parsed = urlparse(base_url)
    except ValueError:
        fail(ProviderConfigurationError, 'invalid provider URL')
    if parsed.scheme not in {'http', 'https'} or not parsed.netloc:
        fail(ProviderConfigurationError, 'provider URL must use HTTP or HTTPS')
    if parsed.scheme == 'http' and parsed.hostname not in {
        '127.0.0.1',
        'localhost',
        '::1',
    }:
        fail(
            ProviderConfigurationError,
            'provider URL must use HTTPS outside loopback',
        )


def _completion(document: object) -> Completion:
    if not isinstance(document, dict):
        fail(ProviderError, 'provider response must be an object')
    choices = document.get('choices')
    if not isinstance(choices, list) or not choices:
        fail(ProviderError, _MISSING_CONTENT)
    if not isinstance(choices[0], dict):
        fail(ProviderError, _MISSING_CONTENT)
    message = choices[0].get('message')
    if not isinstance(message, dict):
        fail(ProviderError, _MISSING_CONTENT)
    message_content = message.get(_CONTENT_KEY)
    if not isinstance(message_content, str):
        fail(ProviderError, _MISSING_CONTENT)
    usage_map = document.get('usage')
    usage_map = usage_map if isinstance(usage_map, dict) else {}
    return Completion(
        content=message_content,
        model=_response_model(document),
        request_id=document.get('id') if isinstance(document.get('id'), str) else None,
        prompt_tokens=_usage_int(usage_map, 'prompt_tokens'),
        completion_tokens=_usage_int(usage_map, 'completion_tokens'),
        total_tokens=_usage_int(usage_map, 'total_tokens'),
    )


def _response_model(document: dict[object, object]) -> str:
    model = document.get('model')
    return model if isinstance(model, str) else ''


def _usage_int(usage: dict[object, object], key: str) -> int | None:
    token_value = usage.get(key)
    return (
        token_value
        if isinstance(token_value, int) and not isinstance(token_value, bool)
        else None
    )


def _usage_float(usage: dict[object, object], key: str) -> float | None:
    value = usage.get(key)
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    numeric = float(value)
    return numeric if math.isfinite(numeric) else None
