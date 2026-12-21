"""Exercise approval and file ownership boundaries before starting SpecMgr."""

from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest
from tests.integration.specmgr_fixtures import (
    DEC,
    DEC_BODY,
    DOC_ID,
    OLD_TEXT,
    REVISION,
    apply,
    document,
)

from invariant_clarification.specmgr_artifacts import SpecMgrArtifactError


class TestApprovalBoundary:
    """Reject invalid inputs before any process or filesystem mutation."""

    @pytest.mark.parametrize('line_ending', ['\r', '\r\n'])
    def test_requires_lf_before_write(self, tmp_path: Path, line_ending: str) -> None:
        """Refuse carriage returns before the native write can normalize them."""
        target = document(tmp_path)
        baseline = target.path.read_bytes()

        with pytest.raises(SpecMgrArtifactError, match='LF line endings'):
            apply(
                tmp_path,
                target,
                new_text=f'Keep one copy.{line_ending}Preserve its position.',
            )

        assert target.path.read_bytes() == baseline

    def test_unknown_yaml_is_not_discarded(self, tmp_path: Path) -> None:
        """An otherwise valid artifact with additional metadata remains intact."""
        target = document(tmp_path)
        baseline = target.path.read_bytes().replace(
            b'---\n\n#', b'audit-owner: preserve this key\n---\n\n#'
        )
        target.path.write_bytes(baseline)

        with pytest.raises(SpecMgrArtifactError, match='unsupported YAML frontmatter'):
            apply(
                tmp_path,
                replace(target, baseline_sha256=sha256(baseline).hexdigest()),
            )

        assert target.path.read_bytes() == baseline

    @pytest.mark.parametrize(
        ('revision', 'body', 'message'),
        [
            ('', DEC_BODY, 'revision'),
            (REVISION, f'{DEC_BODY}\n{OLD_TEXT}\n', 'unique'),
            (REVISION, DEC_BODY.replace(OLD_TEXT, 'Different wording.'), 'unique'),
        ],
    )
    def test_requires_revision_and_unique_match(
        self, tmp_path: Path, revision: str, body: str, message: str
    ) -> None:
        """Neither an absent revision nor a non-unique match authorizes a write."""
        target = document(tmp_path, body=body, revision=revision)
        baseline = target.path.read_bytes()

        with pytest.raises(SpecMgrArtifactError, match=message):
            apply(tmp_path, target)

        assert target.path.read_bytes() == baseline

    def test_requires_kind_and_digest(self, tmp_path: Path) -> None:
        """A different kind or an empty baseline digest cannot authorize a write."""
        target = document(tmp_path)
        baseline = target.path.read_bytes()

        with pytest.raises(SpecMgrArtifactError, match='kind'):
            apply(tmp_path, replace(target, kind='qa'))
        with pytest.raises(SpecMgrArtifactError, match='revision'):
            apply(tmp_path, replace(target, baseline_sha256=''))

        assert target.path.read_bytes() == baseline

    @pytest.mark.parametrize(
        ('kind', 'document_id', 'message'),
        [('req', DOC_ID, 'kind'), (DEC, DOC_ID.upper(), 'canonical UUID')],
    )
    def test_approval_names_supported_kind_and_uuid(
        self, tmp_path: Path, kind: str, document_id: str, message: str
    ) -> None:
        """Reject invalid approval identity instead of normalizing it."""
        target = document(tmp_path)
        baseline = target.path.read_bytes()

        with pytest.raises(SpecMgrArtifactError, match=message):
            apply(tmp_path, replace(target, kind=kind, document_id=document_id))

        assert target.path.read_bytes() == baseline

    def test_rejects_outside_and_linked_paths(self, tmp_path: Path) -> None:
        """Neither a symlink nor a hard link can route writes outside the workspace."""
        outside = document(tmp_path / 'peer')
        baseline = outside.path.read_bytes()
        workspace = tmp_path / 'workspace'
        target = document(workspace)
        alias = target.path.with_name(f'{DOC_ID}-link.md')
        alias.symlink_to(outside.path)

        with pytest.raises(SpecMgrArtifactError, match='outside'):
            apply(workspace, outside)
        with pytest.raises(SpecMgrArtifactError, match='symlink'):
            apply(workspace, replace(target, path=alias))
        with pytest.raises(SpecMgrArtifactError, match='symlink'):
            apply(workspace, target)
        assert target.path.read_bytes() == baseline

        target.path.unlink()
        target.path.hardlink_to(outside.path)
        with pytest.raises(SpecMgrArtifactError, match='hard links'):
            apply(workspace, target)

        assert outside.path.read_bytes() == baseline

    def test_binary_must_be_absolute_and_external(self, tmp_path: Path) -> None:
        """An executable inside the target or resolved from PATH is not authorized."""
        workspace = tmp_path / 'workspace'
        target = document(workspace)
        baseline = target.path.read_bytes()
        external_alias = tmp_path / 'specmgr'
        external_alias.symlink_to(target.path)

        for executable in (Path('specmgr'), workspace / 'specmgr', external_alias):
            with pytest.raises(SpecMgrArtifactError, match='operator-trusted'):
                apply(workspace, target, executable=executable)

        assert target.path.read_bytes() == baseline
