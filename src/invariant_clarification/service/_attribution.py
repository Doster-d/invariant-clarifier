"""Keep the origin of a decision separate from its client-supplied source."""

from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar

from invariant_clarification.domain.validation import required_string

_mcp_call = ContextVar('mcp_call', default=False)


@contextmanager
def unverified_mcp() -> Generator[None]:
    """Scope attribution to a single call, even if it fails or runs concurrently."""
    token = _mcp_call.set(True)
    try:
        yield
    finally:
        _mcp_call.reset(token)


def decision_source(source: str) -> str:
    """Preserve the claimed source without treating an MCP call as human testimony."""
    if not _mcp_call.get():
        return source
    return f'mcp:unverified:{required_string(source, "source")}'
