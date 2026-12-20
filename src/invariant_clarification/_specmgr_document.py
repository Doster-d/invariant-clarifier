"""Bind SpecMgr's document layout and preserve exact body bytes."""

import re
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from stat import S_ISREG

from invariant_clarification._specmgr_types import (
    AuthorizedSpecMgrTarget,
    Refusal,
    SpecMgrArtifactError,
    SpecMgrEditResult,
)

_LAYOUT_DEPTH = 4
_NATIVE_FIELDS = frozenset(
    ('classification', 'created', 'id', 'status', 'type', 'updated', 'version')
)
_SCALAR_LINE = re.compile(
    r"""([a-z]+): ([a-zA-Z0-9][a-zA-Z0-9 ._+/:-]*|'(?:[^']|'')*'|"(?:[^"\\]|\\.)*")"""
)


def canonical_path(path: Path) -> Path:
    """Reject noncanonical or linked paths before using them."""
    if '..' in path.parts:
        raise SpecMgrArtifactError(Refusal.OUTSIDE)
    if path.resolve(strict=True) != path:
        raise SpecMgrArtifactError(Refusal.LINK)
    return path


def artifact_path(docs: Path, path: Path, kind: str) -> Path:
    """Check the requested artifact is in the native docs tree."""
    if not path.is_relative_to(docs):
        raise SpecMgrArtifactError(Refusal.OUTSIDE)
    parts = path.relative_to(docs).parts
    if len(parts) != _LAYOUT_DEPTH:
        raise SpecMgrArtifactError(Refusal.KIND)
    if parts[0] != kind or path.suffix != '.md':
        raise SpecMgrArtifactError(Refusal.KIND)
    return canonical_path(path)


def read_artifact(path: Path) -> bytes:
    """Read an ordinary file without aliases to another tree."""
    file_stat = canonical_path(path).stat()
    if not S_ISREG(file_stat.st_mode) or file_stat.st_nlink != 1:
        raise SpecMgrArtifactError(Refusal.REGULAR_FILE)
    return path.read_bytes()


def _frontmatter_fields(header: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    for line in header.splitlines():
        scalar = _SCALAR_LINE.fullmatch(line)
        if scalar is None:
            raise SpecMgrArtifactError(Refusal.HEADER)
        key, scalar_text = scalar.groups()
        if key not in _NATIVE_FIELDS or key in fields:
            raise SpecMgrArtifactError(Refusal.HEADER)
        fields[key] = scalar_text.strip('\'"')
    return fields


def document_parts(file_bytes: bytes) -> tuple[dict[str, str], str]:
    """Read supported native scalar frontmatter and its unchanged Markdown body."""
    if b'\r' in file_bytes:
        raise SpecMgrArtifactError(Refusal.LINE_ENDING)
    start, boundary, body = file_bytes.decode('utf-8').partition('\n---\n')
    if not start.startswith('---\n') or not boundary:
        raise SpecMgrArtifactError(Refusal.HEADER)
    fields = _frontmatter_fields(start.removeprefix('---\n'))
    return fields, body


def _edited_body(body: str, old_text: str, new_text: str) -> str:
    start = body.find(old_text)
    next_match = body.find(old_text, start + 1)
    if not old_text or start < 0 or next_match >= 0:
        raise SpecMgrArtifactError(Refusal.UNIQUE_MATCH)
    if old_text == new_text:
        raise SpecMgrArtifactError(Refusal.UNCHANGED)
    return body.replace(old_text, new_text, 1)


@dataclass(frozen=True, slots=True)
class DocumentRevision:
    """Approved baseline bytes and the exact native body to match."""

    file_bytes: bytes
    revision: str
    body: str

    @classmethod
    def load(cls, path: Path, target: AuthorizedSpecMgrTarget) -> 'DocumentRevision':
        """Load only the approved byte revision and ordinary native scalar fields."""
        file_bytes = read_artifact(path)
        if sha256(file_bytes).hexdigest() != target.baseline_sha256:
            raise SpecMgrArtifactError(Refusal.STALE)
        fields, disk_body = document_parts(file_bytes)
        revision = fields.get('version')
        if not revision:
            raise SpecMgrArtifactError(Refusal.REVISION)
        identity = fields.get('type'), fields.get('id')
        if identity != (target.kind, target.document_id):
            raise SpecMgrArtifactError(Refusal.IDENTITY)
        return cls(file_bytes, revision, disk_body)

    def prepare(self, old_text: str, new_text: str) -> tuple[str, str]:
        """Refuse edits the native file I/O cannot round-trip verbatim."""
        if '\r' in new_text:
            raise SpecMgrArtifactError(Refusal.LINE_ENDING)
        body = self.body.strip()
        edited = _edited_body(body, old_text, new_text)
        if self.body != f'\n{body}\n' or edited != edited.strip():
            raise SpecMgrArtifactError(Refusal.BODY_BYTES)
        return body, edited

    def verified_result(self, path: Path, body: str) -> SpecMgrEditResult:
        """Return persisted bytes only after checking them independently of MCP."""
        file_bytes = read_artifact(path)
        fields, disk_body = document_parts(file_bytes)
        if disk_body != f'\n{body}\n' or fields.get('version') != self.revision:
            raise SpecMgrArtifactError(Refusal.PERSISTED)
        return SpecMgrEditResult(
            path, self.revision, file_bytes, sha256(file_bytes).hexdigest()
        )
