"""Exercise native G2 through external pytest, Git and SQLite restart."""

# flake8: noqa: WPS201, WPS202
import json
import os
import subprocess
import sys
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from sqlalchemy.exc import IntegrityError
from tests.integration import workspace_fixtures as fixtures
from tests.integration.workspace_expectations import (
    assert_no_authorized_results,
    assert_unrelated_work_preserved,
)
from tests.integration.workspace_git import git_bytes

from invariant_clarification import GeneratedVerificationSet, Observation
from invariant_clarification.atdd_preparation import ExpectedCheck, NodeOutcome
from invariant_clarification.domain.errors import PersistenceConflictError
from invariant_clarification.native_check_binding import (
    NativeCaseCheck,
    NativeCaseResult,
)
from invariant_clarification.native_check_generation import (
    NativeCheckPlan,
    PythonReturnTarget,
    generate_native_check,
)
from invariant_clarification.native_decision_binding import (
    NativeAuthorityPaths,
    NativeRuleStamp,
    bind_native_decision,
    native_approval_section,
    native_rule_stamp,
)
from invariant_clarification.native_preparation_receipt import (
    NativePreparationReceipt,
    NativePreparationScope,
    NativeReceiptError,
)
from invariant_clarification.reqstool_binding import ReqstoolBinding
from invariant_clarification.service import LocalVerificationService
from invariant_clarification.service.artifacts import NativeArtifactEdit
from invariant_clarification.service.models import StateResponse

_REQUIREMENT_ID = 'sample-registry:TARGET'
_SVC_ID = 'sample-registry:SVC_REMOVE_REPEATS'
_NODE_ID = 'checks/test_target.py::test_repeats_are_removed'
_CHECK = ExpectedCheck(_NODE_ID, 'remove-all-repeats')
_GOAL = NativeCaseCheck(_SVC_ID, _CHECK)
_CHANGE_ID = 'remove-repeated-values'
_QA_ID = '2026a001-0000-4000-8000-000000000001'
_DECISION_ID = '2026a002-0000-4000-8000-000000000002'
_REQUIREMENTS = 'requirements.yml'
_CASE_PATH = 'software_verification_cases.yml'
_AUTHORITY = NativeAuthorityPaths(
    f'native/specifications/qa/en/20/{_QA_ID}-repeated-values.md',
    f'native/specifications/dec/en/20/{_DECISION_ID}-repeated-values.md',
    f'openspec/changes/{_CHANGE_ID}/tasks.md',
    _REQUIREMENTS,
    _CASE_PATH,
)
_PREDICATE = 'checks/test_target.predicate.cel'
_TARGET_PATH = 'native_target.py'
_TARGET_SOURCE = b'def remove_repeats(items):\n    return list(dict.fromkeys(items))\n'
_BINDING = ReqstoolBinding(
    _REQUIREMENT_ID,
    '2.10.3',
    'Remove every occurrence of each repeated value.',
    ((_SVC_ID, '1.0.4'),),
)
_REQUIREMENT_BLOB = b"""metadata: {urn: sample-registry, variant: system, title: Sample}
requirements:
  - id: TARGET
    title: Remove repeated values
    significance: shall
    description: Remove every occurrence of each repeated value.
    categories: [functional-suitability]
    revision: "2.10.3"
"""
_CASES_BLOB = b"""cases:
  - id: SVC_REMOVE_REPEATS
    requirement_ids: [TARGET]
    title: Remove every copy of a repeated value
    verification: automated-test
    revision: "1.0.4"
"""
_RUNNER = """
import json
import sys
from pathlib import Path
from types import MappingProxyType

import pytest

from invariant_clarification.atdd_preparation import ExpectedCheck
from invariant_clarification.native_check_binding import NativeCaseCheck
from invariant_clarification.native_check_generation import NativeCheckPlan
from invariant_clarification.native_decision_binding import (
    NativeAuthorityPaths, NativeRuleStamp,
)
from invariant_clarification.native_preparation_receipt import (
    NativePreparationScope, make_native_receipt, observe_native_run,
)
from invariant_clarification.reqstool_binding import ReqstoolBinding

raw = json.loads(sys.argv[1])
planned = {path: Path(path).read_bytes() for path in raw['generated_paths']}
scope_args = raw['scope']
scope_args['normative_paths'] = tuple(scope_args['normative_paths'])
scope_args['required_data'] = tuple(scope_args['required_data'])
scope_args['rule_stamp'] = NativeRuleStamp(**scope_args['rule_stamp'])
scope = NativePreparationScope(**scope_args)
binding_args = raw['binding']
binding_args['svc_revisions'] = tuple(map(tuple, binding_args['svc_revisions']))
binding = ReqstoolBinding(**binding_args)
check = ExpectedCheck(**raw['check'])
plan = NativeCheckPlan(
    NativeCaseCheck(binding.svc_ids[0], check),
    binding.requirement_id, scope.verification_revision, scope.rule_scope,
    scope.required_data, MappingProxyType(planned),
)


def run(plugin):
    return pytest.main(
        ['-q', '-p', 'no:cacheprovider', '--', check.node_id], plugins=[plugin],
    )


files = {**{path: Path(path).read_bytes() for path in scope.normative_paths}, **planned}
observed = observe_native_run(scope, (plan,), Path.cwd(), run)
assert observed.report.exit_code == 1, observed.report
receipt = make_native_receipt(
    scope, binding, (plan,), observed, files,
    authority_paths=NativeAuthorityPaths(**raw['authority_paths']),
)
print(json.dumps(receipt.as_record()))
"""


@dataclass(frozen=True, slots=True)
class _Preparation:
    service: LocalVerificationService
    approved: StateResponse
    receipt: NativePreparationReceipt
    edits: tuple[NativeArtifactEdit, ...]

    def publish(self) -> StateResponse:
        """Publish the exact preparation against its source session revision."""
        return self.service.record_native_preparation(
            self.receipt, self.edits, expected_revision=self.approved.session_revision
        )


def _build_plan(verification: GeneratedVerificationSet) -> NativeCheckPlan:
    return generate_native_check(
        verification,
        _GOAL,
        PythonReturnTarget('native_target', 'remove_repeats'),
        Observation.from_value({'input': [1, 2, 2, 3], 'result': [1, 3]}),
    )


def _observe(
    root: Path, scope: NativePreparationScope, plan: NativeCheckPlan
) -> NativePreparationReceipt:
    manifest = json.dumps(
        {
            'scope': asdict(scope),
            'binding': asdict(_BINDING),
            'check': asdict(_CHECK),
            'generated_paths': list(plan.files),
            'authority_paths': asdict(_AUTHORITY),
        },
    )
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in {'PYTEST_ADDOPTS', 'PYTEST_PLUGINS'}
    }
    env['PYTEST_DISABLE_PLUGIN_AUTOLOAD'] = '1'
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    result = subprocess.run(  # noqa: S603
        [sys.executable, '-c', _RUNNER, manifest],
        cwd=root,
        env=env,
        capture_output=True,
        check=False,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr or result.stdout
    raw = json.loads(result.stdout.splitlines()[-1])
    assert scope.rule_stamp is not None
    receipt = NativePreparationReceipt(
        scope=scope,
        requirement=_BINDING,
        checks=tuple(
            NativeCaseResult(
                row['svc_id'],
                raw['svc_revisions'][row['svc_id']],
                row['node_id'],
                NodeOutcome(row['outcome']),
            )
            for row in raw['checks']
        ),
        validated_files=tuple(sorted(raw['validated_files'].items())),
        approval=bind_native_decision(
            scope.decision_id,
            scope.change_id,
            _BINDING,
            _AUTHORITY,
            {path: (root / path).read_bytes() for path in scope.normative_paths},
            rule_stamp=scope.rule_stamp,
        ),
    )
    assert receipt.as_record() == raw
    return receipt


def _normative_files(stamp: NativeRuleStamp) -> dict[str, bytes]:
    approval_section = native_approval_section(
        _CHANGE_ID, _QA_ID, _BINDING, rule_stamp=stamp
    )
    return {
        _REQUIREMENTS: _REQUIREMENT_BLOB,
        _CASE_PATH: _CASES_BLOB,
        _AUTHORITY.qa_path: _spec_blob(
            'qa',
            _QA_ID,
            'active',
            '# Which values should be removed?\n',
        ),
        _AUTHORITY.decision_path: _spec_blob(
            'dec',
            _DECISION_ID,
            'accepted',
            f'# Remove every copy\n\n## Decision Outcome\n\n{approval_section}\n',
        ),
        _AUTHORITY.tasks_path: (
            '# Tasks\n\n## 1. Implementation\n\n- [ ] 1.1 Apply the approved rule.\n\n'
            '## Reqstool sources\n\n'
            f'- [{_REQUIREMENT_ID}](../../../{_REQUIREMENTS})\n'
            f'- [{_SVC_ID}](../../../{_CASE_PATH})\n'
        ).encode(),
    }


def _spec_blob(kind: str, document_id: str, status: str, body: str) -> bytes:
    return (
        '---\n'
        "created: '2026-01-01T00:00:00.000Z'\n"
        f'id: {document_id}\n'
        f'status: {status}\n'
        f'type: {kind}\n'
        "updated: '2026-01-01T00:00:00.000Z'\n"
        'version: 1.0.0\n'
        f'---\n\n{body}'
    ).encode()


def _install_files(root: Path, files: dict[str, bytes]) -> None:
    for path, blob in files.items():
        output = root / path
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(blob)


@pytest.fixture
def preparation(workspace: fixtures.Workspace, tmp_path: Path) -> _Preparation:  # noqa: WPS210
    """Use a separate target snapshot to execute the generated acceptance check."""
    (workspace.root / _TARGET_PATH).write_bytes(_TARGET_SOURCE)
    (workspace.root / _CASE_PATH).write_bytes(_CASES_BLOB)
    workspace.git('add', '--', _TARGET_PATH, _CASE_PATH)
    workspace.git(
        'commit',
        '--quiet',
        '-m',
        'chore: target baseline',
        '--',
        _TARGET_PATH,
        _CASE_PATH,
    )
    service = workspace.service()
    approved = fixtures.approve_rule(service)
    approved = service.start_native_preparation(
        expected_revision=approved.session_revision
    )
    verification = service.native_verification_set(_BINDING)
    plan = _build_plan(verification)
    stamp = native_rule_stamp(verification)
    normative = _normative_files(stamp)
    scope = NativePreparationScope(
        workspace.head,
        _CHANGE_ID,
        _DECISION_ID,
        approved.verification_set.revision,
        tuple(normative),
        approved.session_id,
        plan.rule_scope,
        plan.required_data,
        rule_stamp=stamp,
    )
    files = {**normative, **plan.files}
    target = tmp_path / 'pytest-sandbox'
    _install_files(
        target, {**files, _TARGET_PATH: _TARGET_SOURCE, 'pytest.ini': b'[pytest]\n'}
    )
    edits = tuple(
        NativeArtifactEdit(path, _CASES_BLOB if path == _CASE_PATH else None, blob)
        for path, blob in files.items()
    )
    return _Preparation(service, approved, _observe(target, scope, plan), edits)


def _assert_expected_red(reopened: StateResponse, approved: StateResponse) -> None:
    verification = reopened.verification_set
    assert (
        verification.requirement_id,
        verification.svc_ids,
        verification.revision,
    ) == (
        _REQUIREMENT_ID,
        [_SVC_ID],
        approved.verification_set.revision,
    )
    authorization = reopened.authorization
    assert reopened.readiness.ready
    assert authorization is not None
    assert (
        authorization.level,
        authorization.change.change_id,
        authorization.basis.basis_id,
    ) == (
        'G2',
        _CHANGE_ID,
        _DECISION_ID,
    )
    assert [
        (check.check_id, check.passed, getattr(check, 'expected_mismatch', False))
        for check in authorization.prepared_checks
    ] == [(_NODE_ID, False, True)]


def _assert_commit_references(
    workspace: fixtures.Workspace,
    reopened: StateResponse,
    commit: str,
    edits: tuple[NativeArtifactEdit, ...],
) -> None:
    change = next(
        record for record in reopened.artifact_results if record.kind == 'change'
    )
    assert change.commit_id == commit
    native_paths = {edit.path for edit in edits}
    written = {edit.path for edit in edits if edit.before != edit.after}
    assert native_paths.intersection(change.changed_paths) == written
    assert change.payload['native_files_format'] == 'sha256-v1'
    _assert_public_native_revisions(change.payload['native_preparation'])
    for path in change.changed_paths:
        if path.startswith('.invariant-clarification/'):
            blob = git_bytes(workspace.root, 'show', f'{commit}:{path}')
            assert b'predicate_expression' not in blob
            assert b'result == [1, 3]' not in blob


def _assert_public_native_revisions(receipt: object) -> None:
    assert isinstance(receipt, dict)
    assert receipt['requirement_revision'] == '2.10.3'
    assert receipt['svc_revisions'] == {_SVC_ID: '1.0.4'}
    approval = receipt['native_approval']
    assert isinstance(approval, dict)
    assert (approval['qa_id'], approval['decision_version'], approval['paths']) == (
        _QA_ID,
        '1.0.0',
        asdict(_AUTHORITY),
    )


@SVCs(
    'invariant-clarification:SVC_CORE_APP_0001.4',
    'invariant-clarification:SVC_CORE_APP_0003.3',
)
def test_native_red_survives_restart(
    workspace: fixtures.Workspace,
    preparation: _Preparation,
) -> None:
    """Bind G2 to native bytes without turning the expected red check into a pass."""
    authorized = preparation.publish()
    commit = workspace.head
    assert (
        workspace.git('show', '-s', '--format=%P', commit)
        == preparation.receipt.scope.base_commit
    )
    for edit in preparation.edits:
        assert git_bytes(workspace.root, 'show', f'{commit}:{edit.path}') == edit.after
    assert_unrelated_work_preserved(workspace)
    reopened = workspace.service().open_project()
    assert workspace.head == commit
    assert reopened.authorization == authorized.authorization
    assert reopened.session_revision == preparation.approved.session_revision + 1
    _assert_expected_red(reopened, preparation.approved)
    _assert_commit_references(workspace, reopened, commit, preparation.edits)
    assert_no_authorized_results(
        LocalVerificationService(workspace.database).open_project()
    )


@SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
def test_stale_native_proof_is_rejected(
    workspace: fixtures.Workspace,
    preparation: _Preparation,
) -> None:
    """Reject wrong revisions, bytes, or an empty native plan before publication."""
    receipt, edits = preparation.receipt, preparation.edits
    record = preparation.service.record_native_preparation
    revision = preparation.approved.session_revision
    with pytest.raises(PersistenceConflictError):
        record(receipt, edits, expected_revision=revision - 1)
    for unacceptable in (
        replace(receipt, scope=replace(receipt.scope, verification_revision=0)),
        replace(receipt, scope=replace(receipt.scope, session_id='other-session')),
        replace(receipt, checks=()),
        replace(receipt, approval=None),
        replace(receipt, scope=replace(receipt.scope, rule_stamp=None)),
    ):
        with pytest.raises(NativeReceiptError):
            record(unacceptable, edits, expected_revision=revision)
    wrong_blob = replace(edits[0], after=b'not validated')
    with pytest.raises(NativeReceiptError):
        record(receipt, (wrong_blob, *edits[1:]), expected_revision=revision)
    with pytest.raises(PersistenceConflictError):
        record(receipt, (), expected_revision=revision)
    assert workspace.head == receipt.scope.base_commit
    assert not (workspace.root / _REQUIREMENTS).exists()
    assert_no_authorized_results(workspace.service().open_project())


def test_native_record_requires_opt_in(
    workspace: fixtures.Workspace,
    preparation: _Preparation,
    tmp_path: Path,
) -> None:
    """Prepared evidence cannot select the native gate on its own."""
    service = LocalVerificationService(
        tmp_path / 'not-opted-in.sqlite3', project_root=workspace.root
    )
    approved = fixtures.approve_rule(service)
    with pytest.raises(PersistenceConflictError, match='start native preparation'):
        service.record_native_preparation(
            preparation.receipt,
            preparation.edits,
            expected_revision=approved.session_revision,
        )
    assert workspace.head == preparation.receipt.scope.base_commit
    assert_no_authorized_results(service.get_state())


def test_native_proof_requires_original_head(
    workspace: fixtures.Workspace,
    preparation: _Preparation,
) -> None:
    """A different base revision cannot be published using old pytest evidence."""
    workspace.git('commit', '--allow-empty', '--only', '-m', 'chore: advance HEAD')
    advanced = workspace.head
    with pytest.raises(PersistenceConflictError):
        preparation.publish()
    assert workspace.head == advanced
    assert not (workspace.root / _REQUIREMENTS).exists()
    reopened = workspace.service().open_project()
    assert reopened.session_revision == preparation.approved.session_revision
    assert_no_authorized_results(reopened)


@pytest.mark.parametrize(
    'mutation',
    [
        pytest.param((_PREDICATE, b'result == [1, 3]', b'true'), id='oracle'),
        pytest.param(
            (_AUTHORITY.decision_path, b'status: accepted', b'status: proposed'),
            id='decision',
        ),
    ],
)
def test_native_proof_rechecks_prepared_bytes(
    workspace: fixtures.Workspace,
    preparation: _Preparation,
    mutation: tuple[str, bytes, bytes],
) -> None:
    """Self-consistent file hashes cannot replace the oracle or its acceptance."""
    substituted = _substitute_file_bytes(preparation, mutation)
    with pytest.raises(ValueError, match=r'approved expressions|accepted'):
        substituted.publish()
    assert workspace.head == preparation.receipt.scope.base_commit
    assert not (workspace.root / mutation[0]).exists()


def _substitute_file_bytes(
    preparation: _Preparation, mutation: tuple[str, bytes, bytes]
) -> _Preparation:
    path, before, after = mutation
    edits = tuple(
        replace(edit, after=edit.after.replace(before, after))
        if edit.path == path
        else edit
        for edit in preparation.edits
    )
    receipt = replace(
        preparation.receipt,
        validated_files=tuple(
            sorted((edit.path, sha256(edit.after).hexdigest()) for edit in edits),
        ),
    )
    return replace(preparation, receipt=receipt, edits=edits)


def test_native_stamp_must_match_current_rule(
    workspace: fixtures.Workspace,
    preparation: _Preparation,
) -> None:
    """Even a DEC that agrees with a forged stamp cannot approve a different rule."""
    original = preparation.receipt.scope.rule_stamp
    assert original is not None
    changed = replace(original, sha256='0' * len(original.sha256))
    substituted = _substitute_file_bytes(
        preparation,
        (_AUTHORITY.decision_path, original.sha256.encode(), changed.sha256.encode()),
    )
    scope = replace(substituted.receipt.scope, rule_stamp=changed)
    receipt = replace(
        substituted.receipt,
        scope=scope,
        approval=bind_native_decision(
            scope.decision_id,
            scope.change_id,
            _BINDING,
            _AUTHORITY,
            {edit.path: edit.after for edit in substituted.edits},
            rule_stamp=changed,
        ),
    )
    with pytest.raises(NativeReceiptError, match='current rule'):
        replace(substituted, receipt=receipt).publish()
    assert workspace.head == preparation.receipt.scope.base_commit


@pytest.mark.parametrize('path', [_PREDICATE, _CASE_PATH])
def test_native_drift_revokes_g2(
    workspace: fixtures.Workspace,
    preparation: _Preparation,
    path: str,
) -> None:
    """Revoke G2 even when drift affects a registry that was not staged."""
    authorized = preparation.publish()
    with pytest.raises(PersistenceConflictError):
        fixtures.submit_check(preparation.service, authorized, fixtures.FIRST_CHECK)
    (workspace.root / path).write_bytes(b'true')
    assert_no_authorized_results(preparation.service.get_state())
    reopened = workspace.service()
    with pytest.raises(PersistenceConflictError):
        reopened.open_project()
    with pytest.raises(PersistenceConflictError):
        fixtures.submit_check(reopened, authorized, fixtures.FIRST_CHECK)
    assert_no_authorized_results(reopened.get_state())


def test_g2_requires_the_bound_native_commit(
    workspace: fixtures.Workspace,
    preparation: _Preparation,
) -> None:
    """A byte-equivalent replacement commit cannot restore native G2."""
    preparation.publish()
    commit = workspace.head
    workspace.git('commit', '--amend', '--only', '-m', 'chore: replace native commit')
    assert workspace.head != commit
    assert_no_authorized_results(workspace.service().open_project())


def test_native_opt_in_disables_demo_on_reopen(workspace: fixtures.Workspace) -> None:
    """Keep the chosen native gate across restarts even before native proof exists."""
    service = workspace.service()
    initial = fixtures.approve_rule(service)
    demo = fixtures.submit_check(service, initial, fixtures.FIRST_CHECK)
    assert demo.readiness.ready
    head = workspace.head
    native = service.start_native_preparation(expected_revision=demo.session_revision)
    assert_no_authorized_results(native)
    fresh = workspace.service()
    assert_no_authorized_results(fresh.open_project())
    with pytest.raises(PersistenceConflictError, match='cannot use demo checks'):
        fixtures.submit_check(fresh, native, fixtures.FIRST_CHECK)
    assert workspace.head == head


@pytest.mark.parametrize('failure', ['baseline', 'permissions', 'git-read'])
def test_native_preflight_releases_its_intent(
    workspace: fixtures.Workspace,
    preparation: _Preparation,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    """A rejected baseline must not reserve the approved session revision."""
    mistaken = replace(preparation.edits[0], before=b'not in the original commit')
    attempted = (mistaken, *preparation.edits[1:])
    exception, diagnostic = PersistenceConflictError, 'native artifact baseline'
    if failure == 'permissions':
        exception, diagnostic = PermissionError, 'cannot read approved file'
        _deny_native_read(monkeypatch, workspace.root / mistaken.path, diagnostic)
    elif failure == 'git-read':
        exception, diagnostic = RuntimeError, 'cannot read baseline Git blob'
        _deny_git_blob_read(
            monkeypatch, workspace.git('rev-parse', f'HEAD:{_CASE_PATH}'), diagnostic
        )
        # Reach the tracked case blob before the conflicting new-file baseline.
        attempted = (*preparation.edits[1:], mistaken)
    with pytest.raises(exception, match=diagnostic):
        preparation.service.record_native_preparation(
            preparation.receipt,
            attempted,
            expected_revision=preparation.approved.session_revision,
        )
    monkeypatch.undo()
    assert workspace.head == preparation.receipt.scope.base_commit
    assert not (workspace.root / mistaken.path).exists()
    reopened = workspace.service()
    previous = reopened.open_project()
    assert previous.session_revision == preparation.approved.session_revision
    assert_no_authorized_results(previous)
    published = reopened.record_native_preparation(
        preparation.receipt,
        preparation.edits,
        expected_revision=previous.session_revision,
    )
    assert published.readiness.ready
    assert_unrelated_work_preserved(workspace)


def _deny_native_read(
    monkeypatch: pytest.MonkeyPatch, target: Path, diagnostic: str
) -> None:
    read_bytes = Path.read_bytes

    def deny_read(path: Path) -> bytes:
        if path == target:
            raise PermissionError(diagnostic)
        return read_bytes(path)

    monkeypatch.setattr(Path, 'read_bytes', deny_read)


def _deny_git_blob_read(
    monkeypatch: pytest.MonkeyPatch, blob_id: str, diagnostic: str
) -> None:
    run = subprocess.run

    def fail_git_read(
        argv: list[str], **kwargs: Any
    ) -> subprocess.CompletedProcess[bytes]:
        if argv[0] == 'git' and argv[-3:] == ['cat-file', 'blob', blob_id]:
            raise subprocess.CalledProcessError(128, argv, stderr=diagnostic.encode())
        return run(argv, **kwargs)

    monkeypatch.setattr(subprocess, 'run', fail_git_read)


def test_native_retry_requires_exact_intent(  # noqa: WPS210
    workspace: fixtures.Workspace,
    preparation: _Preparation,
) -> None:
    """Recover post-commit SQLite failure without reinterpreting edits or decisions."""
    with (
        fixtures.reject_sqlite_write(
            workspace.database, 'INSERT ON project_artifact_revisions'
        ),
        pytest.raises(IntegrityError, match=fixtures.SQLITE_FAILURE),
    ):
        preparation.publish()
    commit = workspace.head
    receipt, edits = preparation.receipt, preparation.edits
    assert commit != receipt.scope.base_commit
    fresh = workspace.service()
    assert_no_authorized_results(fresh.open_project())
    revision = preparation.approved.session_revision
    other_base = replace(receipt, scope=replace(receipt.scope, base_commit=commit))
    other_binding = replace(
        receipt.requirement, description='Different native wording.'
    )
    other_before = replace(edits[0], before=b'other baseline')
    for replay, replay_edits in (
        (other_base, edits),
        (replace(receipt, requirement=other_binding), edits),
        (receipt, (other_before, *edits[1:])),
    ):
        with pytest.raises(PersistenceConflictError):
            fresh.record_native_preparation(
                replay, replay_edits, expected_revision=revision
            )
    assert workspace.head == commit
    assert_no_authorized_results(fresh.get_state())
    recovered = fresh.record_native_preparation(
        receipt, edits, expected_revision=revision
    )
    assert recovered.readiness.ready
    assert workspace.head == commit
    assert workspace.service().open_project().authorization == recovered.authorization
