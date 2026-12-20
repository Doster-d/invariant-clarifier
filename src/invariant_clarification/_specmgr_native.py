"""Bind exact native responses to a private, operator-selected MCP process."""

from dataclasses import dataclass
from os import defpath
from pathlib import Path

from fastmcp import Client
from fastmcp.client.client import CallToolResult
from fastmcp.client.transports import StdioTransport

from invariant_clarification._specmgr_types import Refusal, SpecMgrArtifactError

_TOOL_TIMEOUT = 10
_ENABLED = '1'


def native_client(executable: Path, root: Path, docs: Path) -> Client[StdioTransport]:
    """Use only the operator-selected installation; never search ambient PATH."""
    if not executable.is_absolute() or executable.is_relative_to(root):
        raise SpecMgrArtifactError(Refusal.EXECUTABLE)
    installed = executable.resolve(strict=True)
    if installed.is_relative_to(root):
        raise SpecMgrArtifactError(Refusal.EXECUTABLE)
    env = dict.fromkeys(('LOGNAME', 'SHELL', 'TERM', 'USER'), '')
    env.update(
        {
            'HOME': str(root),
            'LANG': 'C.UTF-8',
            'PATH': defpath,
            'PYTHONDONTWRITEBYTECODE': _ENABLED,
            'PYTHON_DOTENV_DISABLED': _ENABLED,
            'SPECMGR_DOCS_DIR': str(docs),
            'SPECMGR_FEAT_WARMUP_DISABLED': _ENABLED,
            'SPECMGR_MCP_TRANSPORT': 'stdio',
            'SPECMGR_SIMILARITY_DISABLED': _ENABLED,
            'TMPDIR': str(root),
        }
    )
    transport = StdioTransport(
        command=str(installed),
        args=['mcp'],
        env=env,
        cwd=str(root),
        keep_alive=False,
    )
    return Client(transport, timeout=_TOOL_TIMEOUT, init_timeout=_TOOL_TIMEOUT)


def _structured(reply: CallToolResult) -> dict[str, object]:
    if reply.is_error or reply.structured_content is None:
        raise SpecMgrArtifactError(Refusal.STRUCTURED)
    return reply.structured_content


@dataclass(frozen=True, slots=True)
class NativeArtifact:
    """Native access limited to an approved document's type and identity."""

    client: Client[StdioTransport]
    document_id: str
    kind: str
    language: str

    @property
    def locator(self) -> dict[str, str]:
        """Arguments selecting the approved native document variant."""
        return {'id': self.document_id, 'language': self.language}

    async def verify_path(self, path: Path) -> None:
        """Ensure the native UUID maps to exactly the authorized path."""
        reply = await self.client.call_tool(
            f'list_{self.kind}',
            {'glob': self.document_id, 'language': self.language},
            raise_on_error=False,
        )
        listing = _structured(reply)
        rows = listing.get('results')
        if not isinstance(rows, list) or len(rows) != 1:
            raise SpecMgrArtifactError(Refusal.UNIQUE_PATH)
        if listing.get('total') != 1:
            raise SpecMgrArtifactError(Refusal.UNIQUE_PATH)
        row = rows[0]
        identity = None
        if isinstance(row, dict):
            identity = row.get('id'), row.get('path')
        if identity != (self.document_id, str(path)):
            raise SpecMgrArtifactError(Refusal.UNIQUE_PATH)

    async def frontmatter(self) -> dict[str, object]:
        """Read the exact structured native metadata snapshot."""
        reply = await self.client.call_tool(
            f'get_{self.kind}', self.locator, raise_on_error=False
        )
        document = _structured(reply).get('result')
        metadata = document.get('frontmatter') if isinstance(document, dict) else None
        if not isinstance(metadata, dict):
            raise SpecMgrArtifactError(Refusal.NATIVE_HEADER)
        return metadata

    async def verify_body(self, body: str) -> None:
        """Check both the structured and raw MCP body outputs."""
        reply = await self.client.call_tool(
            f'get_{self.kind}', {**self.locator, 'raw': True}, raise_on_error=False
        )
        response_body = _structured(reply)
        if response_body != {'result': body} or len(reply.content) != 1:
            raise SpecMgrArtifactError(Refusal.NATIVE_BODY)
        block = reply.content[0]
        if block.type != 'text' or block.text != body:
            raise SpecMgrArtifactError(Refusal.NATIVE_BODY)

    async def edit(self, old_text: str, new_text: str) -> dict[str, object]:
        """Request a native exact replacement, which validates before writing."""
        reply = await self.client.call_tool(
            'edit',
            {
                **self.locator,
                'type': self.kind,
                'old_str': old_text,
                'new_str': new_text,
                'replace_all': False,
            },
            raise_on_error=False,
        )
        metadata = _structured(reply).get('result')
        if not isinstance(metadata, dict):
            raise SpecMgrArtifactError(Refusal.NATIVE_HEADER)
        if metadata.get('valid') is False:
            raise SpecMgrArtifactError(Refusal.VALIDATION)
        if not isinstance(metadata.get('updated'), str):
            raise SpecMgrArtifactError(Refusal.NATIVE_HEADER)
        return metadata
