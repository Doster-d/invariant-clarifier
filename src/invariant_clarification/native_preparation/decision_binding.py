"""Bind accepted native approval and OpenSpec sources to tested project bytes."""

import json
import posixpath
import re
from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
from typing import ClassVar

from invariant_clarification.domain.errors import fail
from invariant_clarification.integrations.specmgr._document import document_parts
from invariant_clarification.integrations.specmgr._types import SpecMgrArtifactError
from invariant_clarification.reqstool_binding import ReqstoolBinding
from invariant_clarification.verification import GeneratedVerificationSet

_UUID = re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')
_CHANGE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]*')
_RULE_DIGEST = re.compile(r'[0-9a-f]{64}')
_APPROVAL_MARKER = '**Native approval**'
_APPROVAL_LINE = f'\n{_APPROVAL_MARKER}\n'
_RAW_BLOCK = re.compile(
    r'<[!?]|</?[A-Za-z]|(?m:^[ \t]*(?:>[ \t]*|(?:[-+*]|\d+[.)])[ \t]+)*[`~]{3})'
)
_SOURCE_LINE = re.compile(r'- \[([A-Za-z0-9._:/+@ -]+)\]\(([A-Za-z0-9._/-]+)\)')
_SOURCE_HEADING = '## Reqstool sources'


class NativeDecisionBindingError(ValueError):
    """The tested files do not establish the selected native approval."""


@dataclass(frozen=True, slots=True)
class NativeAuthorityPaths:
    """Canonical project-relative paths selected by the trusted preparer."""

    _doc_depth: ClassVar[int] = 4
    _bad_path_parts: ClassVar[frozenset[str]] = frozenset(('', '.', '..', '.git'))

    qa_path: str
    decision_path: str
    tasks_path: str
    requirements_path: str
    svc_path: str

    def require_change(self, change_id: str) -> None:
        """Require both native documents and the exact selected change path."""
        expected = f'openspec/changes/{change_id}/tasks.md'
        if not _CHANGE.fullmatch(change_id) or self.tasks_path != expected:
            fail(NativeDecisionBindingError, 'OpenSpec tasks path must match change')
        qa_root = self._document_root(self.qa_path, 'qa')
        if qa_root != self._document_root(self.decision_path, 'dec'):
            fail(NativeDecisionBindingError, 'QA and DEC need one SpecMgr docs root')
        self._path_parts(self.requirements_path)
        self._path_parts(self.svc_path)
        roles = (
            self.qa_path,
            self.decision_path,
            self.tasks_path,
            self.requirements_path,
            self.svc_path,
        )
        if len(set(roles)) != len(roles):
            fail(NativeDecisionBindingError, 'native authority paths must be distinct')

    def require_sources(
        self, files: Mapping[str, bytes], requirement: ReqstoolBinding
    ) -> None:
        """Check exact task source names and export-selected tested paths."""
        selected = {self.requirements_path, self.svc_path}
        if not selected <= files.keys():
            fail(NativeDecisionBindingError, 'Reqstool source files were not tested')
        cases = sorted(requirement.svc_ids)
        if not cases or len(cases) != len(set(cases)):
            fail(NativeDecisionBindingError, 'approval needs distinct automated cases')
        expected = [(requirement.requirement_id, self.requirements_path)]
        expected.extend((case, self.svc_path) for case in cases)
        if self._linked_sources(files.get(self.tasks_path)) != expected:
            fail(NativeDecisionBindingError, 'OpenSpec names other Reqstool sources')

    def _linked_sources(self, blob: bytes | None) -> list[tuple[str, str]]:
        matches = _NativeAuthorityFiles.section_bodies(
            self._task_text(blob), _SOURCE_HEADING
        )
        if len(matches) != 1 or not matches[0].startswith('\n\n'):
            fail(NativeDecisionBindingError, 'expected one Reqstool sources block')
        lines = matches[0].removeprefix('\n\n').rstrip('\n').split('\n')
        return [self._linked_source(line) for line in lines]

    def _task_text(self, blob: bytes | None) -> str:
        if blob is None:
            fail(NativeDecisionBindingError, 'selected OpenSpec tasks were not tested')
        try:
            tasks = blob.decode('utf-8')
        except UnicodeError as error:
            msg = 'OpenSpec tasks sources must use UTF-8'
            raise NativeDecisionBindingError(msg) from error
        if (
            '\r' in tasks
            or tasks.startswith(('---\n', '\ufeff'))
            or _RAW_BLOCK.search(tasks)
        ):
            fail(NativeDecisionBindingError, 'OpenSpec tasks sources must be visible')
        return tasks

    def _linked_source(self, line: str) -> tuple[str, str]:
        match = _SOURCE_LINE.fullmatch(line)
        if not match:
            fail(NativeDecisionBindingError, 'OpenSpec sources need visible links')
        identity, source = match.groups()
        if source.startswith('/'):
            fail(NativeDecisionBindingError, 'Reqstool sources must be local links')
        base, _, _ = self.tasks_path.rpartition('/')
        return identity, posixpath.normpath(f'{base}/{source}')

    @classmethod
    def _document_root(cls, path: str, kind: str) -> list[str]:
        parts = cls._path_parts(path)
        if (
            len(parts) < cls._doc_depth
            or parts[-cls._doc_depth] != kind
            or not path.endswith('.md')
        ):
            fail(NativeDecisionBindingError, 'invalid native SpecMgr document layout')
        return parts[: -cls._doc_depth]

    @classmethod
    def _path_parts(cls, path: str) -> list[str]:
        parts = path.split('/')
        if any(part.casefold() in cls._bad_path_parts for part in parts):
            fail(NativeDecisionBindingError, 'canonical native authority path required')
        if '\\' in path or not path.isprintable():
            fail(NativeDecisionBindingError, 'canonical native authority path required')
        return parts


@dataclass(frozen=True, slots=True)
class NativeDecisionEvidence:
    """Selected authority files, actual accepted DEC version, and active QA ID."""

    paths: NativeAuthorityPaths
    decision_version: str
    qa_id: str


@dataclass(frozen=True, slots=True)
class NativeRuleStamp:
    """Revision and SHA-256 identity of the complete approved local rule."""

    revision: int
    sha256: str

    def __post_init__(self) -> None:
        """Reject a stamp that cannot be represented as a canonical fact line."""
        is_integer = isinstance(self.revision, int) and not isinstance(
            self.revision, bool
        )
        if not is_integer or self.revision < 1:
            fail(NativeDecisionBindingError, 'native rule revision must be positive')
        if not isinstance(self.sha256, str) or not _RULE_DIGEST.fullmatch(self.sha256):
            fail(NativeDecisionBindingError, 'native rule stamp needs a SHA-256 digest')

    @classmethod
    def from_verification(
        cls, verification_set: GeneratedVerificationSet
    ) -> 'NativeRuleStamp':
        """Identify exact property and CEL source in the native-rule-v1 format."""
        property_model = verification_set.property
        candidate = verification_set.candidate
        if property_model is None or candidate is None:
            fail(NativeDecisionBindingError, 'native stamp needs a complete local rule')
        record = {
            'format': 'native-rule-v1',
            'requirement_id': verification_set.requirement_id,
            'requirement_revision': verification_set.requirement_revision.revision,
            'revision': verification_set.revision,
            'svc_ids': verification_set.svc_ids,
            'property': property_model.to_dict(),
            'candidate': candidate.to_dict(enclosing_property=property_model),
        }
        source = json.dumps(
            record, ensure_ascii=False, sort_keys=True, separators=(',', ':')
        )
        return cls(verification_set.revision, sha256(source.encode()).hexdigest())


native_rule_stamp = NativeRuleStamp.from_verification


def native_approval_section(
    change_id: str,
    qa_id: str,
    requirement: ReqstoolBinding,
    rule_stamp: NativeRuleStamp,
) -> str:
    """Render the canonical approval block for the DEC Decision Outcome."""
    req_ref = f'{requirement.requirement_id}@{requirement.requirement_revision}'
    lines = [
        _APPROVAL_MARKER,
        '',
        f'- Change: `{change_id}`',
        f'- QA: `{qa_id}`',
        f'- Requirement: `{req_ref}`',
        f'- Rule: `{rule_stamp.revision}@{rule_stamp.sha256}`',
    ]
    lines.extend(
        f'- Verification: `{svc_id}@{revision}`'
        for svc_id, revision in sorted(requirement.svc_revisions)
    )
    return '\n'.join(lines)


def bind_native_decision(  # noqa: PLR0913, WPS211
    decision_id: str,
    change_id: str,
    requirement: ReqstoolBinding,
    paths: NativeAuthorityPaths,
    files: Mapping[str, bytes],
    *,
    rule_stamp: NativeRuleStamp,
) -> NativeDecisionEvidence:
    """Join trusted SpecMgr/Reqstool results to the exact tested native bytes.

    The preparer owns native lint, semantic validation, and selecting the files.
    OpenSpec uses a canonical Reqstool sources section linking exact qualified
    IDs to the tested files selected by the native export producer. Raw HTML
    and fences are outside the supported authority Markdown subset.
    """
    paths.require_change(change_id)
    authority = _NativeAuthorityFiles(files)
    qa_id = authority.active_qa(paths.qa_path)
    approval = native_approval_section(change_id, qa_id, requirement, rule_stamp)
    version = authority.accepted_decision(paths.decision_path, decision_id, approval)
    paths.require_sources(files, requirement)
    return NativeDecisionEvidence(paths, version, qa_id)


@dataclass(frozen=True, slots=True)
class _NativeAuthorityFiles:
    _outcome_heading: ClassVar[str] = '## Decision Outcome'
    _sections: ClassVar[re.Pattern[str]] = re.compile(
        r'(?m)^( {0,3}#{1,6}(?=[ \t]|$).*)$'
    )

    files: Mapping[str, bytes]

    @classmethod
    def section_bodies(cls, markdown: str, heading: str) -> list[str]:
        sections = iter(cls._sections.split(markdown))
        next(sections)  # Preamble before the first heading.
        pairs = zip(sections, sections, strict=True)
        return [body for title, body in pairs if title == heading]

    def active_qa(self, path: str) -> str:
        header, _ = self._document(path, 'qa', 'active')
        qa_id = header.get('id', '')
        if not _UUID.fullmatch(qa_id):
            fail(NativeDecisionBindingError, 'native QA must have a canonical UUID')
        return qa_id

    def accepted_decision(self, path: str, decision_id: str, approval: str) -> str:
        header, body = self._document(path, 'dec', 'accepted')
        if not _UUID.fullmatch(decision_id) or header.get('id') != decision_id:
            fail(NativeDecisionBindingError, 'native DEC must match the selected UUID')
        version = header.get('version', '')
        if not version.strip() or version.casefold() == 'null':
            fail(NativeDecisionBindingError, 'native DEC needs an explicit version')
        self._require_approval(body, approval)
        return version

    def _document(
        self, path: str, kind: str, status: str
    ) -> tuple[dict[str, str], str]:
        blob = self.files.get(path)
        if blob is None:
            fail(NativeDecisionBindingError, f'native {kind.upper()} was not tested')
        try:
            header, body = document_parts(blob)
        except (SpecMgrArtifactError, UnicodeError) as error:
            msg = f'invalid native {kind.upper()} frontmatter'
            raise NativeDecisionBindingError(msg) from error
        if header.get('type') != kind or header.get('status') != status:
            fail(NativeDecisionBindingError, f'native {kind.upper()} must be {status}')
        return header, body

    def _require_approval(self, body: str, approval: str) -> None:
        if _RAW_BLOCK.search(body):
            fail(NativeDecisionBindingError, 'native approval is not visible Markdown')
        matching = [
            section.partition(_APPROVAL_LINE)[2].rstrip('\n')
            for section in self.section_bodies(body, self._outcome_heading)
        ]
        facts = approval.removeprefix(f'{_APPROVAL_MARKER}\n')
        if body.count(_APPROVAL_LINE) != 1 or matching != [facts]:
            fail(NativeDecisionBindingError, 'native approval differs from the binding')
