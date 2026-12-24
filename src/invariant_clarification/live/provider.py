"""Real OpenAI-compatible provider boundary for live experiment sessions."""  # noqa: WPS202

# flake8: noqa: WPS202
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from http.client import HTTPMessage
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
