"""Bind only current and visible native decision evidence."""

from dataclasses import replace

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs

from invariant_clarification.integrations.specmgr import _markdown
from invariant_clarification.native_preparation.decision_binding import (
    NativeAuthorityPaths,
    NativeDecisionBindingError,
    NativeDecisionEvidence,
    NativeRuleStamp,
    bind_native_decision,
    native_approval_section,
    native_rule_stamp,
)
from invariant_clarification.reqstool_binding import ReqstoolBinding
from invariant_clarification.verification import (
    RequirementRevision,
    generate_verification_set,
)

_DEC = '2026a002-0000-4000-8000-000000000002'
_QA = '2026a001-0000-4000-8000-000000000001'
_CHANGE = 'remove-repeats'
_PATHS = NativeAuthorityPaths(
    f'native/specifications/qa/en/20/{_QA}-question.md',
    f'native/specifications/dec/en/20/{_DEC}-choice.md',
    'openspec/changes/remove-repeats/tasks.md',
    'registry/requirements.yml',
    'registry/software_verification_cases.yml',
)
_CASE_NONE = 'sample:SVC_NONE'
_REQUIREMENT = ReqstoolBinding(
    'sample:REPEATS',
    '2.10.3',
    'Remove repeated values.',
    ((_CASE_NONE, '1.0.4'), ('sample:SVC_ONE', '2.0.0')),
)
_DIGEST = 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
_STAMP = NativeRuleStamp(4, _DIGEST)
_LOCAL_RULE = RequirementRevision(
    requirement_id=_REQUIREMENT.requirement_id,
    revision=4,
    description='Remove repeated values.',
    scope='one list operation',
    required_data=('input', 'result'),
    svc_ids=_REQUIREMENT.svc_ids,
    applicability_expression='true',
    sufficiency_expression='true',
    predicate_expression='result == [1, 3]',
)
_APPROVAL = f"""**Native approval**

- Change: `{_CHANGE}`
- QA: `{_QA}`
- Requirement: `sample:REPEATS@2.10.3`
- Rule: `4@{_DIGEST}`
- Verification: `sample:SVC_NONE@1.0.4`
- Verification: `sample:SVC_ONE@2.0.0`"""
_DEC_HEADER = f'---\ntype: dec\nid: {_DEC}\nstatus: accepted\nversion: 4.12.2\n---\n\n'
_SOURCE_LINKS = b"""\
- [sample:REPEATS](../../../registry/requirements.yml)
- [sample:SVC_NONE](../../../registry/software_verification_cases.yml)
- [sample:SVC_ONE](../../../registry/software_verification_cases.yml)
"""
_SOURCE_SECTION = b''.join((b'## Reqstool sources\n\n', _SOURCE_LINKS))
_TASKS = b''.join(
    (b'## 1. Delivery\n\n- [ ] Implement removal behavior.\n\n', _SOURCE_SECTION)
)


def _files(approval: str = _APPROVAL) -> dict[str, bytes]:
    return {
        _PATHS.qa_path: f'---\ntype: qa\nid: {_QA}\nstatus: active\n---\n'.encode(),
        _PATHS.decision_path: (
            f'{_DEC_HEADER}# Choice\n\n## Decision Outcome\n\n'
            f'Apply the clarified rule.\n\n{approval}\n\n### Consequences\n'
        ).encode(),
        _PATHS.tasks_path: _TASKS,
        _PATHS.requirements_path: b'requirements: []\n',
        _PATHS.svc_path: b'cases: []\n',
        'alternate/requirements.yml': b'requirements: []\n',
        'alternate/software_verification_cases.yml': b'cases: []\n',
    }


@pytest.mark.parametrize(
    ('before', 'after'),
    [
        pytest.param('2.10.3', '2.10.2', id='stale-requirement'),
        pytest.param('1.0.4', '1.0.3', id='stale-case'),
        pytest.param(_CASE_NONE, 'another:SVC_NONE', id='wrong-case-namespace'),
        pytest.param(_QA, _DEC, id='unrelated-qa'),
        pytest.param('- Verification: `sample:SVC_ONE@2.0.0`', '', id='missing-case'),
        pytest.param('**Native approval**', _APPROVAL, id='duplicate-block'),
        pytest.param(
            '**Native approval**', '```md\n**Native approval**', id='hidden-block'
        ),
        pytest.param(
            '**Native approval**',
            '## Source\n\n**Native approval**',
            id='wrong-section',
        ),
    ],
)
def test_rejects_mismatched_native_approval(before: str, after: str) -> None:
    """An accepted DEC cannot authorize different or hidden trace facts."""
    files = _files(_APPROVAL.replace(before, after))
    with pytest.raises(NativeDecisionBindingError, match='approval'):
        bind_native_decision(
            _DEC, _CHANGE, _REQUIREMENT, _PATHS, files, rule_stamp=_STAMP
        )


@pytest.mark.parametrize(
    ('before', 'after'),
    [
        pytest.param('status: accepted', 'status: proposed', id='unaccepted-dec'),
        pytest.param('version: 4.12.2\n', '', id='missing-dec-version'),
        pytest.param('type: dec', 'type: qa', id='wrong-kind'),
        pytest.param(_DEC, _QA, id='wrong-dec-id'),
    ],
)
def test_rejects_incompatible_frontmatter(before: str, after: str) -> None:
    """A matching body cannot substitute for the decision's native identity."""
    files = _files()
    files[_PATHS.decision_path] = files[_PATHS.decision_path].replace(
        before.encode(), after.encode(), 1
    )
    with pytest.raises(NativeDecisionBindingError, match='DEC'):
        bind_native_decision(
            _DEC, _CHANGE, _REQUIREMENT, _PATHS, files, rule_stamp=_STAMP
        )


class TestAuthorityMarkdown:
    """Canonical authority sections rely on visible Markdown structure."""

    def test_binds_actual_native_dec_revision(self) -> None:
        """Render the approved lines and bind the selected DEC's actual version."""
        rendered = native_approval_section(_CHANGE, _QA, _REQUIREMENT, _STAMP)
        assert rendered == _APPROVAL
        assert bind_native_decision(
            _DEC, _CHANGE, _REQUIREMENT, _PATHS, _files(rendered), rule_stamp=_STAMP
        ) == NativeDecisionEvidence(_PATHS, '4.12.2', _QA)

    def test_non_authority_headings_are_ignored(self) -> None:
        """Only actual top-level headings identify authority sections."""
        files = _files()
        files[_PATHS.decision_path] = files[_PATHS.decision_path].replace(
            b'# Choice\n\n',
            b'# Choice\n\n> ## Decision Outcome\n\n    ## Decision Outcome\n\n',
        )
        files[_PATHS.tasks_path] = (
            b'## Notes\n\n> ## Reqstool sources\n\n    ## Reqstool sources\n\n'
            + files[_PATHS.tasks_path]
        )
        assert bind_native_decision(
            _DEC, _CHANGE, _REQUIREMENT, _PATHS, files, rule_stamp=_STAMP
        ) == NativeDecisionEvidence(_PATHS, '4.12.2', _QA)

    @pytest.mark.parametrize(
        ('path', 'suffix'),
        [
            (_PATHS.decision_path, b'Consequences\n============\n'),
            (_PATHS.tasks_path, b'\nNotes\n-----\n'),
        ],
        ids=['decision', 'tasks'],
    )
    def test_allows_unrelated_setext_boundary(self, path: str, suffix: bytes) -> None:
        """A top-level Setext heading ends, but cannot supply, native authority."""
        files = _files()
        files[path] = files[path].removesuffix(b'### Consequences\n') + suffix
        assert bind_native_decision(
            _DEC, _CHANGE, _REQUIREMENT, _PATHS, files, rule_stamp=_STAMP
        ) == NativeDecisionEvidence(_PATHS, '4.12.2', _QA)

    def test_preserves_body_before_setext_boundary(self) -> None:
        """End at the title without normalizing whitespace in the authority body."""
        heading = '## Reqstool sources'
        body = '\n\n- Link with a hard break  \n\n'
        document = f'{heading}{body}Notes\n-----'
        assert _markdown.authority_section(document, heading) == body

    @pytest.mark.parametrize('ending', ['', '\n'], ids=['no-final-lf', 'final-lf'])
    def test_preserves_body_at_end_of_document(self, ending: str) -> None:
        """Do not append a separator when the source ends inside the section."""
        heading = '## Reqstool sources'
        body = f'\n\n- Link with a hard break  {ending}'
        assert _markdown.authority_section(f'{heading}{body}', heading) == body

    @pytest.mark.parametrize(
        ('path', 'suffix'),
        [
            (_PATHS.decision_path, b'\n## Decision Outcome ##\n'),
            (_PATHS.tasks_path, b'\n## Notes\n\nReqstool sources\n----------------\n'),
            (_PATHS.tasks_path, b'\n    ## Reqstool sources\n'),
            (_PATHS.tasks_path, b'\n- Example\n  ~~~\n  ## Reqstool sources\n'),
        ],
        ids=['closed-atx', 'setext', 'indented-code', 'nested-open-fence'],
    )
    def test_refuses_ambiguous_authority(self, path: str, suffix: bytes) -> None:
        """Equivalent titles and code blocks do not establish another authority."""
        files = _files()
        files[path] += suffix
        reason = 'approval' if path == _PATHS.decision_path else 'sources'
        with pytest.raises(NativeDecisionBindingError, match=reason):
            bind_native_decision(
                _DEC, _CHANGE, _REQUIREMENT, _PATHS, files, rule_stamp=_STAMP
            )


class TestNativeAuthorityInputs:
    """Only distinct, tested inputs can supply authority for the selected change."""

    @pytest.mark.parametrize(
        'other_path',
        [
            'openspec/changes/other-change/tasks.md',
            'openspec/changes/./remove-repeats/tasks.md',
        ],
    )
    def test_rejects_a_different_tasks_path(self, other_path: str) -> None:
        """Even exact task contents must come from the selected OpenSpec change."""
        files = _files()
        files[other_path] = files.pop(_PATHS.tasks_path)
        with pytest.raises(NativeDecisionBindingError, match='tasks path'):
            bind_native_decision(
                _DEC,
                _CHANGE,
                _REQUIREMENT,
                replace(_PATHS, tasks_path=other_path),
                files,
                rule_stamp=_STAMP,
            )

    @pytest.mark.parametrize(
        ('paths', 'error'),
        [
            pytest.param(
                replace(_PATHS, qa_path='other/qa/en/20/question.md'),
                'one SpecMgr docs root',
                id='split-docs-roots',
            ),
            pytest.param(
                replace(_PATHS, qa_path='native/specifications/qa/question.md'),
                'SpecMgr document layout',
                id='wrong-doc-layout',
            ),
            pytest.param(
                replace(_PATHS, svc_path=_PATHS.requirements_path),
                'authority paths must be distinct',
                id='reused-source',
            ),
            pytest.param(
                replace(_PATHS, svc_path='registry/./cases.yml'),
                'canonical native authority path',
                id='path-alias',
            ),
            pytest.param(
                replace(_PATHS, svc_path='registry/cases\n.yml'),
                'canonical native authority path',
                id='control-character',
            ),
        ],
    )
    def test_rejects_misplaced_authority(
        self, paths: NativeAuthorityPaths, error: str
    ) -> None:
        """Valid contents cannot make a misplaced or reused file authoritative."""
        files = _files()
        files[paths.qa_path] = files[_PATHS.qa_path]
        files[paths.svc_path] = files[_PATHS.svc_path]
        with pytest.raises(NativeDecisionBindingError, match=error):
            bind_native_decision(
                _DEC, _CHANGE, _REQUIREMENT, paths, files, rule_stamp=_STAMP
            )

    @pytest.mark.parametrize(
        ('path', 'blob', 'error'),
        [
            (_PATHS.qa_path, None, 'QA was not tested'),
            (_PATHS.tasks_path, None, 'tasks were not tested'),
            (_PATHS.svc_path, None, 'source files were not tested'),
            (_PATHS.tasks_path, b'\xff', 'sources must use UTF-8'),
            (_PATHS.qa_path, b'\xff', 'invalid native QA frontmatter'),
            (_PATHS.decision_path, b'# Decision\n', 'invalid native DEC frontmatter'),
            (
                _PATHS.qa_path,
                f'---\ntype: qa\nid: {_QA.upper()}\nstatus: active\n---\n'.encode(),
                'QA must have a canonical UUID',
            ),
        ],
    )
    def test_refuses_bad_authority_file(
        self, path: str, blob: bytes | None, error: str
    ) -> None:
        """Authority named by its path must still be tested and readable."""
        files = _files()
        if blob is None:
            files.pop(path)
        else:
            files[path] = blob
        with pytest.raises(NativeDecisionBindingError, match=error):
            bind_native_decision(
                _DEC, _CHANGE, _REQUIREMENT, _PATHS, files, rule_stamp=_STAMP
            )

    @pytest.mark.parametrize(
        'cases',
        [(), ((_CASE_NONE, '1.0.4'), (_CASE_NONE, '2.0.0'))],
        ids=['no-automated-cases', 'repeated-case-at-two-revisions'],
    )
    def test_rejects_incomplete_case_binding(
        self, cases: tuple[tuple[str, str], ...]
    ) -> None:
        """Even a DEC spelling out the full export cannot approve an invalid set."""
        requirement = replace(_REQUIREMENT, svc_revisions=cases)
        files = _files(native_approval_section(_CHANGE, _QA, requirement, _STAMP))
        with pytest.raises(
            NativeDecisionBindingError, match='distinct automated cases'
        ):
            bind_native_decision(
                _DEC, _CHANGE, requirement, _PATHS, files, rule_stamp=_STAMP
            )

    @pytest.mark.parametrize(
        ('revision', 'digest', 'error'),
        [(0, _DIGEST, 'revision'), (True, _DIGEST, 'revision'), (4, 'abc', 'SHA-256')],
    )
    def test_rejects_unrepresentable_rule_stamp(
        self, revision: int, digest: str, error: str
    ) -> None:
        """Only positive revisions and complete canonical digests can be approved."""
        with pytest.raises(NativeDecisionBindingError, match=error):
            NativeRuleStamp(revision, digest)

    def test_stamp_preserves_implicit_owner(self) -> None:
        """A DEC approved before candidate ownership still identifies the rule."""
        artifacts = generate_verification_set(_LOCAL_RULE)
        assert artifacts.candidate is not None
        previous = replace(artifacts.candidate, property_id=None)
        reviewed = native_rule_stamp(replace(artifacts, candidate=previous))
        assert native_rule_stamp(artifacts) == reviewed

        foreign = replace(previous, property_id='sample:OTHER:property')
        assert native_rule_stamp(replace(artifacts, candidate=foreign)) != reviewed

    @pytest.mark.parametrize('artifact', ['property', 'candidate'])
    @SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
    def test_draft_rule_cannot_get_an_approval_stamp(self, artifact: str) -> None:
        """A missing property or candidate cannot acquire a native approval stamp."""
        draft = replace(generate_verification_set(_LOCAL_RULE), **{artifact: None})
        with pytest.raises(NativeDecisionBindingError, match='complete local rule'):
            native_rule_stamp(draft)


@pytest.mark.parametrize(
    ('before', 'after'),
    [
        pytest.param(b'sample:REPEATS', b'sample:REPEATS_OTHER', id='substring'),
        pytest.param(
            b'/requirements.yml', b'/software_verification_cases.yml', id='swap'
        ),
        pytest.param(
            b'/registry/requirements.yml', b'/absent/requirements.yml', id='absent'
        ),
        pytest.param(b'/registry/', b'/alternate/', id='other-tested-registry'),
        pytest.param(b'../../../registry/', b'/registry/', id='absolute'),
        pytest.param(b'../../../registry/', b'../../../../registry/', id='outside'),
        pytest.param(b'../../../registry/', b'https://example.org/', id='remote'),
        pytest.param(b'requirements.yml)', b'requirements.yml#row)', id='fragment'),
        pytest.param(b'requirements.yml)', b'requirements.yml?row)', id='query'),
        pytest.param(b'[sample:REPEATS]', b'![sample:REPEATS]', id='image'),
        pytest.param(b'[sample:REPEATS]', rb'\[sample:REPEATS]', id='escaped-label'),
        pytest.param(
            b'[sample:REPEATS](../../../registry/requirements.yml)',
            b'`[sample:REPEATS](../../../registry/requirements.yml)`',
            id='code-span',
        ),
        pytest.param(
            b'../../../registry/requirements.yml',
            b'../../../reg`ignored`istry/requirements.yml',
            id='split-href',
        ),
        pytest.param(b'# 1. Delivery', b'# 1. Delivery\n\n<!--', id='comment'),
        pytest.param(b'## 1. Delivery', b'```md\n## 1. Delivery', id='code-block'),
        pytest.param(
            _SOURCE_SECTION,
            b''.join(
                (
                    b'[Guide](guide.md "See these IDs:\n',
                    _SOURCE_LINKS.replace(b'- [', b'['),
                    b'")\n',
                )
            ),
            id='multiline-title',
        ),
    ],
)
def test_rejects_unlinked_reqstool_identities(before: bytes, after: bytes) -> None:
    """Only exact visible named links to tested Reqstool sources count."""
    files = _files()
    files[_PATHS.tasks_path] = _TASKS.replace(before, after)
    with pytest.raises(NativeDecisionBindingError, match='sources'):
        bind_native_decision(
            _DEC, _CHANGE, _REQUIREMENT, _PATHS, files, rule_stamp=_STAMP
        )


@pytest.mark.parametrize(
    'field',
    ['applicability_expression', 'sufficiency_expression', 'predicate_expression'],
)
def test_rejects_a_different_local_cel_rule(field: str) -> None:
    """Unchanged external and local revision numbers cannot approve new CEL."""
    reviewed = native_rule_stamp(generate_verification_set(_LOCAL_RULE))
    changed = replace(_LOCAL_RULE, **{field: f' {getattr(_LOCAL_RULE, field)}'})
    fresh_stamp = native_rule_stamp(generate_verification_set(changed))
    files = _files(native_approval_section(_CHANGE, _QA, _REQUIREMENT, reviewed))
    bind_native_decision(
        _DEC, _CHANGE, _REQUIREMENT, _PATHS, files, rule_stamp=reviewed
    )
    with pytest.raises(NativeDecisionBindingError, match='approval'):
        bind_native_decision(
            _DEC, _CHANGE, _REQUIREMENT, _PATHS, files, rule_stamp=fresh_stamp
        )
