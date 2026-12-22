"""Apply loopback address and proxy policy at the MCP boundary."""

from ipaddress import ip_address

import httpx2
from fastmcp.client.transports import (
    ClientTransport,
    SSETransport,
    StreamableHttpTransport,
    infer_transport,
)

_DEFAULT_HTTP_TIMEOUT = 30.0


def loopback_host(host: str) -> str:
    """Normalize a loopback address, rejecting other listener hosts."""
    message = 'MCP server host must be a loopback address or localhost.'
    try:
        address = ip_address('127.0.0.1' if host.lower() == 'localhost' else host)
    except ValueError:
        raise ValueError(message) from None
    if not address.is_loopback:
        raise ValueError(message)
    return str(address)


def mcp_client_target(url: str) -> str | ClientTransport:
    """Keep FastMCP's default transport policy except for loopback HTTP URLs."""
    try:
        endpoint = httpx2.URL(url)
    except (httpx2.InvalidURL, ValueError):
        return url
    if endpoint.scheme not in {'http', 'https'}:
        return url
    try:
        loopback_host(endpoint.host)
    except ValueError:
        return url

    transport = infer_transport(url)
    if isinstance(transport, (StreamableHttpTransport, SSETransport)):
        transport.httpx_client_factory = _direct_http_client
    return transport


def _direct_http_client(
    headers: dict[str, str] | None = None,
    timeout: httpx2.Timeout | None = None,
    auth: httpx2.Auth | None = None,
    **_options: object,
) -> httpx2.AsyncClient:
    # An explicit transport bypasses proxies without changing certificate trust.
    return httpx2.AsyncClient(
        headers=headers,
        timeout=(
            httpx2.Timeout(_DEFAULT_HTTP_TIMEOUT, read=None)
            if timeout is None
            else timeout
        ),
        auth=auth,
        transport=httpx2.AsyncHTTPTransport(),
    )
