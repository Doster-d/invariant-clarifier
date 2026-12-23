"""Bind exact native responses to a private, operator-selected MCP process."""

from dataclasses import dataclass
from os import defpath, devnull
from pathlib import Path

from fastmcp import Client
from fastmcp.client.transports import StdioTransport
from fastmcp.exceptions import McpError

from invariant_clarification.integrations.specmgr._types import (
    Refusal,
    SpecMgrArtifactError,
)

_TOOL_TIMEOUT = 10
_ENABLED = '1'
_BODY_READ = 'body read'
_EDIT = 'edit'
_METADATA_READ = 'metadata read'
_PATH_LOOKUP = 'path lookup'


def native_client(executable: Path, root: Path, docs: Path) -> Client[StdioTransport]:
    """Use only the operator-selected installation; never search ambient PATH."""
    if not executable.is_absolute() or executable.is_relative_to(root):
        raise SpecMgrArtifactError(Refusal.EXECUTABLE)
    installed = executable.resolve(strict=True)
    if installed.is_relative_to(root):
        raise SpecMgrArtifactError(Refusal.EXECUTABLE)
    env: dict[str, str] = dict.fromkeys(('LOGNAME', 'SHELL', 'TERM', 'USER'), '')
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
        log_file=Path(devnull),
    )
    return Client(
        transport,
        timeout=_TOOL_TIMEOUT,
        init_timeout=_TOOL_TIMEOUT,
        log_handler=_discard_log,
    )


async def _discard_log(_message: object) -> None:
    """Keep MCP diagnostics that can contain document content out of operator logs."""


def _failure(operation: str, reason: Refusal) -> SpecMgrArtifactError:
    message = f'SpecMgr {operation}: {reason}'
    if operation == _EDIT:
        message = f'{message}; discard the workspace'
    return SpecMgrArtifactError(message)


@dataclass(frozen=True, slots=True)
class NativeArtifact:
    """Native access limited to an approved document's type and identity."""

    client: Client[StdioTransport]
    document_id: str
    kind: str
    language: str

    @property
    def locator(self) -> dict[str, object]:
        """Arguments selecting the approved native document variant."""
        return {'id': self.document_id, 'language': self.language}

    async def verify_path(self, path: Path) -> None:
        """Ensure the native UUID maps to exactly the authorized path."""
        listing, _ = await self._call(
            _PATH_LOOKUP,
            f'list_{self.kind}',
            {'glob': self.document_id, 'language': self.language},
        )
        rows = listing.get('results')
        if not isinstance(rows, list):
            raise _failure(_PATH_LOOKUP, Refusal.MALFORMED)
        if len(rows) != 1 or listing.get('total') != 1:
            raise SpecMgrArtifactError(Refusal.UNIQUE_PATH)
        row = rows[0]
        identity = None
        if isinstance(row, dict):
            identity = row.get('id'), row.get('path')
        if identity != (self.document_id, str(path)):
            raise SpecMgrArtifactError(Refusal.UNIQUE_PATH)

    async def frontmatter(self) -> dict[str, object]:
        """Read the exact structured native metadata snapshot."""
        operation = f'get_{self.kind}'
        response, _ = await self._call(_METADATA_READ, operation, self.locator)
        document = response.get('result')
        metadata = document.get('frontmatter') if isinstance(document, dict) else None
        if not isinstance(metadata, dict):
            raise _failure(_METADATA_READ, Refusal.MALFORMED)
        return metadata

    async def verify_body(self, body: str) -> None:
        """Check both the structured and raw MCP body outputs."""
        response, text = await self._call(
            _BODY_READ, f'get_{self.kind}', {**self.locator, 'raw': True}
        )
        if response != {'result': body} or text != body:
            raise _failure(_BODY_READ, Refusal.NATIVE_BODY)

    async def edit(self, old_text: str, new_text: str) -> dict[str, object]:
        """Request a native exact replacement, which validates before writing."""
        response, _ = await self._call(
            _EDIT,
            'edit',
            {
                **self.locator,
                'type': self.kind,
                'old_str': old_text,
                'new_str': new_text,
                'replace_all': False,
            },
        )
        metadata = response.get('result')
        if not isinstance(metadata, dict):
            raise _failure(_EDIT, Refusal.MALFORMED)
        if metadata.get('valid') is False:
            raise SpecMgrArtifactError(Refusal.VALIDATION)
        if not isinstance(metadata.get('updated'), str):
            raise _failure(_EDIT, Refusal.MALFORMED)
        return metadata

    async def _call(
        self, operation: str, name: str, arguments: dict[str, object]
    ) -> tuple[dict[str, object], str | None]:
        try:
            reply = await self.client.call_tool_mcp(name, arguments)
        except (McpError, OSError, RuntimeError):
            raise _failure(operation, Refusal.CALL_FAILED) from None
        if reply.is_error:
            raise _failure(operation, Refusal.REJECTED)
        response = reply.structured_content
        if not isinstance(response, dict):
            raise _failure(operation, Refusal.MALFORMED)
        blocks = reply.content
        if len(blocks) == 1 and blocks[0].type == 'text':
            return response, blocks[0].text
        return response, None
