"""Approval, result, and refusal contracts for native SpecMgr edits."""

import re
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path


class Refusal(StrEnum):
    """Reasons selection or verification could not proceed."""

    OUTSIDE = 'SpecMgr path is outside the authorized workspace or docs root'
    LINK = 'SpecMgr paths must not contain a symlink'
    REGULAR_FILE = 'SpecMgr artifact must be a regular file without hard links'
    KIND = 'SpecMgr document kind or native path layout does not match approval'
    UUID = 'SpecMgr document ID must be a canonical UUID'
    DIGEST = 'SpecMgr baseline revision requires an explicit SHA-256 digest'
    STALE = 'SpecMgr artifact baseline is stale'
    HEADER = 'SpecMgr artifact has unsupported YAML frontmatter'
    REVISION = 'SpecMgr artifact requires an explicit revision'
    UNIQUE_MATCH = 'SpecMgr edit requires a unique exact body match'
    UNCHANGED = 'SpecMgr edit must change the matched body text'
    LINE_ENDING = 'SpecMgr body edits require LF line endings'
    BODY_BYTES = 'SpecMgr would not preserve the exact edited body bytes'
    EXECUTABLE = 'SpecMgr executable must be operator-trusted, absolute and external'
    REJECTED = 'tool rejected the request'
    MALFORMED = 'malformed success reply'
    CALL_FAILED = 'tool call did not complete'
    UNIQUE_PATH = 'SpecMgr UUID does not identify a unique authorized path'
    NATIVE_BODY = 'tool did not return the exact body'
    VALIDATION = 'SpecMgr validation rejected the edited body'
    NATIVE_HEADER = 'SpecMgr returned unexpected document frontmatter'
    IDENTITY = 'SpecMgr document kind, UUID or revision does not match approval'
    PERSISTED = 'SpecMgr did not persist the exact approved edit'
    POST_EDIT = 'SpecMgr post-edit verification failed; discard the workspace'
    PROCESS = 'Could not complete the isolated SpecMgr edit'


class SpecMgrArtifactError(ValueError):
    """The approved edit or the native SpecMgr response could not be verified."""


@dataclass(frozen=True, slots=True, kw_only=True)
class AuthorizedSpecMgrTarget:
    """Trusted approval binding; never construct this directly from a tool request."""

    kind: str
    path: Path
    document_id: str
    baseline_sha256: str

    def validate(self) -> None:
        """Check approval identity and required digest before any I/O."""
        if self.kind not in {'qa', 'dec'}:
            raise SpecMgrArtifactError(Refusal.KIND)
        uuid_pattern = r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}'
        if not re.fullmatch(uuid_pattern, self.document_id):
            raise SpecMgrArtifactError(Refusal.UUID)
        if not re.fullmatch(r'[0-9a-f]{64}', self.baseline_sha256):
            raise SpecMgrArtifactError(Refusal.DIGEST)


@dataclass(frozen=True, slots=True)
class SpecMgrEditResult:
    """Verified bytes, digest, and unchanged native revision at the authorized path."""

    path: Path
    revision: str
    file_bytes: bytes
    sha256: str
