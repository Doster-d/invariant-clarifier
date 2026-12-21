"""Exercise native document layout, scalar input and exact rewrite refusals."""

import asyncio
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest
from tests.integration.specmgr_fixtures import (
    DEC_BODY,
    DOCS_ROOT,
    NEW_TEXT,
    OLD_TEXT,
    UNUSED_EXECUTABLE,
    apply,
    document,
)

from invariant_clarification.specmgr_artifacts import (
    SpecMgrArtifactError,
    apply_specmgr_edit,
)

_BAD_HEADER = 'unsupported YAML frontmatter'
_STATUS = b'status: accepted'


class TestWorkspaceLayout:
    """Require the native layout without normalizing ownership boundaries."""

    @pytest.mark.parametrize(
        'relative_path',
        ['dec/en/sample.md', 'dec/en/20/nested/sample.md', 'dec/en/20/sample.txt'],
    )
    def test_target_requires_native_markdown_layout(
        self, tmp_path: Path, relative_path: str
    ) -> None:
        """A byte-identical file is not approved when its native layout is invalid."""
        target = document(tmp_path)
        baseline = target.path.read_bytes()
        misplaced = tmp_path / DOCS_ROOT / relative_path
        misplaced.parent.mkdir(parents=True, exist_ok=True)
        misplaced.write_bytes(baseline)

        with pytest.raises(SpecMgrArtifactError, match='native path layout'):
            apply(tmp_path, replace(target, path=misplaced))

        assert misplaced.read_bytes() == target.path.read_bytes() == baseline

    def test_parent_component_is_not_normalized(self, tmp_path: Path) -> None:
        """Even a parent traversal back into the workspace is not an approved path."""
        target = document(tmp_path)
        baseline = target.path.read_bytes()

        with pytest.raises(
            SpecMgrArtifactError, match='outside the authorized workspace'
        ):
            apply(tmp_path / '..' / tmp_path.name, target)

        assert target.path.read_bytes() == baseline

    def test_docs_root_cannot_select_a_peer(self, tmp_path: Path) -> None:
        """An explicit docs directory does not grant ownership of another workspace."""
        workspace = tmp_path / 'workspace'
        workspace.mkdir()
        peer = tmp_path / 'peer'
        target = document(peer)
        baseline = target.path.read_bytes()

        with pytest.raises(
            SpecMgrArtifactError, match='outside the authorized workspace'
        ):
            asyncio.run(
                apply_specmgr_edit(
                    workspace,
                    target,
                    executable=UNUSED_EXECUTABLE,
                    docs_root=peer / DOCS_ROOT,
                    replacement=(OLD_TEXT, NEW_TEXT),
                )
            )

        assert target.path.read_bytes() == baseline

    def test_target_must_be_a_file(self, tmp_path: Path) -> None:
        """A directory using a valid artifact name is not editable."""
        target = document(tmp_path)
        target.path.unlink()
        target.path.mkdir()
        child = target.path / 'owned.txt'
        child.write_text('Directory content.', encoding='utf-8')

        with pytest.raises(SpecMgrArtifactError, match='regular file'):
            apply(tmp_path, target)

        assert child.read_text(encoding='utf-8') == 'Directory content.'


class TestDocumentInput:
    """Refuse malformed approved bytes or changes the native writer cannot preserve."""

    @pytest.mark.parametrize(
        ('old_bytes', 'new_bytes', 'message'),
        [
            (b'\n', b'\r\n', 'LF line endings'),
            (b'---\ncreated:', b'created:', _BAD_HEADER),
            (b'\n---\n\n#', b'\n\n#', _BAD_HEADER),
            (_STATUS, b'status: accepted\nstatus: draft', _BAD_HEADER),
            (_STATUS, b'status: [accepted]', _BAD_HEADER),
            (_STATUS, b'status: accepted # audit', _BAD_HEADER),
            (_STATUS, b"status: 'accep'ted'", _BAD_HEADER),
            (_STATUS, rb'status: "accepted\"', _BAD_HEADER),
            (_STATUS, b'status: "accep"ted"', _BAD_HEADER),
            (_STATUS, b'status: "', _BAD_HEADER),
            (_STATUS, b'status:accepted', _BAD_HEADER),
            (_STATUS, b'status: ', _BAD_HEADER),
            (b'# Preserve', b'# \xff Preserve', 'Could not complete the isolated'),
        ],
    )
    def test_refuses_malformed_approved_bytes(
        self, tmp_path: Path, old_bytes: bytes, new_bytes: bytes, message: str
    ) -> None:
        """A matching digest does not authorize rewriting malformed bytes."""
        target = document(tmp_path)
        malformed = target.path.read_bytes().replace(old_bytes, new_bytes)
        target.path.write_bytes(malformed)
        approved = replace(target, baseline_sha256=sha256(malformed).hexdigest())

        with pytest.raises(SpecMgrArtifactError, match=message):
            apply(tmp_path, approved)

        assert target.path.read_bytes() == malformed

    @pytest.mark.parametrize(
        ('body', 'old_text', 'new_text', 'message'),
        [
            (DEC_BODY, OLD_TEXT, OLD_TEXT, 'must change'),
            (DEC_BODY, '', NEW_TEXT, 'unique exact'),
            (f'{DEC_BODY}\naaa\n', 'aa', NEW_TEXT, 'unique exact'),
            (f'{DEC_BODY}\n', OLD_TEXT, NEW_TEXT, 'exact edited body bytes'),
            (
                DEC_BODY,
                'Synthetic acceptance fixture.',
                'Revised source. ',
                'exact edited body bytes',
            ),
        ],
    )
    def test_refuses_nonroundtrippable_edit(
        self, tmp_path: Path, body: str, old_text: str, new_text: str, message: str
    ) -> None:
        """Do not write a no-op, ambiguous match, or silently trimmed body."""
        target = document(tmp_path, body=body)
        baseline = target.path.read_bytes()

        with pytest.raises(SpecMgrArtifactError, match=message):
            apply(tmp_path, target, old_text=old_text, new_text=new_text)

        assert target.path.read_bytes() == baseline
