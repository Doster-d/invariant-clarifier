"""Check which failures the public terminal client exposes to callers."""

import asyncio
from types import SimpleNamespace
from typing import Never

import pytest

from invariant_clarification import tui


async def _raise_unrelated_error(name: str, _arguments: dict[str, object]) -> Never:
    message = f'Invalid structured content returned by tool {name}: local client bug'
    raise RuntimeError(message) from TypeError


async def _invalid_reply(_name: str, _arguments: dict[str, object]) -> SimpleNamespace:
    return SimpleNamespace(structured_content={})


def test_mcp_preserves_error_with_unrelated_cause() -> None:
    """Propagate a matching RuntimeError when its cause is not schema validation."""
    client = tui.McpVerificationClient(_raise_unrelated_error)
    with pytest.raises(RuntimeError, match='local client bug'):
        asyncio.run(client.get_state())


def test_mcp_client_raises_public_response_error() -> None:
    """Allow callers to catch invalid replies using the public TUI namespace."""
    client = tui.McpVerificationClient(_invalid_reply)
    with pytest.raises(tui.VerificationResponseError, match='invalid structured data'):
        asyncio.run(client.get_state())
