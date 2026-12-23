# flake8: noqa: WPS202, WPS226
"""Bind external preparation to the same checked files and approved CEL."""

import asyncio
import json
import os
import sys
from dataclasses import asdict, replace
from errno import EACCES
from pathlib import Path
from typing import Any

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs

from invariant_clarification import (
    GeneratedVerificationSet,
    Observation,
    RequirementRevision,
    Verdict,
    generate_verification_set,
)
from invariant_clarification.atdd_preparation import (
    ExpectedCheck,
    NodeEvidence,
    NodeOutcome,
    PhaseEvidence,
    PreparationEvidence,
    PreparationIssue,
    PreparationPlugin,
    PreparationReason,
)
from invariant_clarification.native_preparation.check_binding import (
    NativeCaseCheck,
    NativeCheckBindingError,
)
from invariant_clarification.native_preparation.check_generation import (
    NativeCheckPlan,
    PythonReturnTarget,
    generate_native_check,
)
from invariant_clarification.native_preparation.decision_binding import (
    NativeAuthorityPaths,
    NativeDecisionEvidence,
    NativeRuleStamp,
    native_approval_section,
    native_rule_stamp,
)
from invariant_clarification.native_preparation.receipt import (
    NativePreparationReceipt,
    NativePreparationScope,
    NativeReceiptError,
    NativeRunEvidence,
    make_native_receipt,
    observe_native_run,
)
from invariant_clarification.reqstool_binding import ReqstoolBinding

_SVC_ID = 'receipt-test:SVC_0001'
_REQ_ID = 'receipt-test:REQ_0001'
_TEST_FILE = 'tests/test_target.py'
_NODE = f'{_TEST_FILE}::test_transform'
_SPEC_FILE = 'docs/reqstool/requirements.yml'
_TARGET = PythonReturnTarget('receipt_sample_target', 'transform')
_NEEDED = ('input', 'result')
_SCOPE = 'one operation'
_CHANGE_ID = 'sample-change'
_QA_ID = '2026a001-0000-4000-8000-000000000001'
_DECISION_ID = '2026a002-0000-4000-8000-000000000002'
_DECISION_VERSION = '1.2.3'
_NATIVE_INPUT = b'native input fixture\n'
_AUTHORITY = NativeAuthorityPaths(
    'docs/qa/en/20/question.md',
    'docs/dec/en/20/decision.md',
    'openspec/changes/sample-change/tasks.md',
    _SPEC_FILE,
    'docs/reqstool/software_verification_cases.yml',
)
type _PreparedRun = tuple[NativeCheckPlan, dict[str, bytes], NativeRunEvidence]
type _ApprovedReceipt = tuple[NativePreparationReceipt, dict[str, bytes]]
_RUNNER = """
import json
import runpy
import sys
from dataclasses import asdict
from pathlib import Path

import pytest

from invariant_clarification.native_preparation.decision_binding import NativeRuleStamp
from invariant_clarification.native_preparation.receipt import (
    NativePreparationScope,
    NativeReceiptError,
    observe_native_run,
)

fixture_path, project, node, change, serialized_scope = sys.argv[1:]
helpers = runpy.run_path(fixture_path)
scope_args = json.loads(serialized_scope)
for key in ('normative_paths', 'required_data'):
    scope_args[key] = tuple(scope_args[key])
if scope_args['rule_stamp'] is not None:
    scope_args['rule_stamp'] = NativeRuleStamp(**scope_args['rule_stamp'])
scope = NativePreparationScope(**scope_args)
plan = helpers['_plan']([4], node)

def run(plugin):
    status = pytest.main(
        ['-c', 'pytest.ini', '-q', '-p', 'no:cacheprovider', '--', node],
        plugins=[plugin],
    )
    assert status == 0
    if change:
        Path(change).write_bytes(b'native input changed during observation\\n')
    return status

try:
    observed = observe_native_run(scope, (plan,), Path(project), run)
except NativeReceiptError as error:
    print(json.dumps({'error': str(error)}))
else:
    print(json.dumps(asdict(observed)))
"""


def _verification() -> GeneratedVerificationSet:
    return generate_verification_set(
        RequirementRevision(
            requirement_id=_REQ_ID,
            revision=1,
            description='Return the observed sample.',
            scope=_SCOPE,
            required_data=_NEEDED,
            svc_ids=(_SVC_ID,),
            interpretation='Keep the sample unchanged',
            applicability_expression='true',
            sufficiency_expression='true',
            predicate_expression='result == input',
        ),
    )


async def _run_pytest(root: Path, arguments: tuple[str, ...]) -> dict[str, Any]:
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in {'PYTEST_ADDOPTS', 'PYTEST_PLUGINS'}
    }
    env['PYTEST_DISABLE_PLUGIN_AUTOLOAD'] = '1'
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        '-c',
        _RUNNER,
        str(Path(__file__).resolve()),
        *arguments,
        cwd=root,
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=15)
    except TimeoutError:
        process.kill()
        await process.wait()
        raise
    assert process.returncode == 0, (stderr or stdout).decode(errors='replace')
    return json.loads(stdout.splitlines()[-1])


def _node_evidence(record: dict[str, Any]) -> NodeEvidence:
    verdict = record['oracle_verdict']
    return NodeEvidence(
        check=ExpectedCheck(**record['check']),
        outcome=NodeOutcome(record['outcome']),
        phases=tuple(PhaseEvidence(**phase) for phase in record['phases']),
        oracle_verdict=Verdict(verdict) if verdict is not None else None,
        observed_mismatch_id=record['observed_mismatch_id'],
    )


def _observe(
    project: Path,
    *,
    actual: Path | None = None,
    node_id: str = _NODE,
    change: str = '',
    scope: NativePreparationScope | None = None,
) -> NativeRunEvidence:
    scope = scope or _scope()
    serialized_scope = json.dumps(asdict(scope))
    args = (str(project), node_id, change, serialized_scope)
    captured = asyncio.run(_run_pytest(actual or project, args))
    if 'error' in captured:
        message = captured['error']
        raise NativeReceiptError(message)
    report = captured['report']
    assert captured['scope'] == json.loads(serialized_scope)
    return NativeRunEvidence(
        scope,
        tuple((path, digest) for path, digest in captured['tested_files']),
        PreparationEvidence(
            ready=report['ready'],
            nodes=tuple(map(_node_evidence, report['nodes'])),
            issues=tuple(
                PreparationIssue(
                    PreparationReason(issue['reason']), issue['node_id'], issue['phase']
                )
                for issue in report['issues']
            ),
            exit_code=report['exit_code'],
            collected_node_ids=tuple(report['collected_node_ids']),
        ),
    )


@pytest.fixture(scope='module')
def prepared(tmp_path_factory: pytest.TempPathFactory) -> _PreparedRun:
    """Run actual generated pytest against the smallest viable target."""
    project = tmp_path_factory.mktemp('receipt-target')
    plan = _plan([4])
    files = {**plan.files, _SPEC_FILE: _NATIVE_INPUT}
    _write_project(project, files)
    observed = _observe(project)
    return plan, files, observed


@pytest.fixture(scope='module')
def approved(tmp_path_factory: pytest.TempPathFactory) -> _ApprovedReceipt:
    """Prepare a real run whose tested snapshot includes the accepted decision."""
    project = tmp_path_factory.mktemp('receipt-with-approval')
    plan = _plan([4])
    stamp = native_rule_stamp(_verification())
    files = _authority_files(stamp)
    scope = replace(
        _scope(),
        decision_id=_DECISION_ID,
        rule_stamp=stamp,
        normative_paths=tuple(files),
    )
    files.update(plan.files)
    _write_project(project, files)
    return (
        make_native_receipt(
            scope,
            _binding(),
            (plan,),
            _observe(project, scope=scope),
            files,
            authority_paths=_AUTHORITY,
        ),
        files,
    )


def _authority_files(stamp: NativeRuleStamp) -> dict[str, bytes]:
    approval = native_approval_section(_CHANGE_ID, _QA_ID, _binding(), stamp)
    qa = f'---\ntype: qa\nid: {_QA_ID}\nstatus: active\n---\n'
    return {
        _AUTHORITY.qa_path: qa.encode(),
        _AUTHORITY.decision_path: (
            f'---\ntype: dec\nid: {_DECISION_ID}\nstatus: accepted\n'
            f'version: {_DECISION_VERSION}\n---\n\n## Decision Outcome\n\n{approval}\n'
        ).encode(),
        _AUTHORITY.tasks_path: (
            '## Reqstool sources\n\n'
            f'- [{_REQ_ID}](../../../{_AUTHORITY.requirements_path})\n'
            f'- [{_SVC_ID}](../../../{_AUTHORITY.svc_path})\n'
        ).encode(),
        _AUTHORITY.requirements_path: b'requirements: []\n',
        _AUTHORITY.svc_path: b'cases: []\n',
    }


def _write_project(project: Path, files: dict[str, bytes]) -> None:
    for path, blob in files.items():
        target = project / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(blob)
    target_file = project / 'receipt_sample_target.py'
    target_file.write_text('def transform(sequence):\n    return list(sequence)\n')
    (project / 'pytest.ini').write_bytes(b'[pytest]\n')


def _plan(example: list[int], node_id: str = _NODE) -> NativeCheckPlan:
    return generate_native_check(
        _verification(),
        NativeCaseCheck(_SVC_ID, ExpectedCheck(node_id, 'changed-sample')),
        _TARGET,
        Observation.from_value({'input': example, 'result': example}),
    )


def _binding() -> ReqstoolBinding:
    return ReqstoolBinding(
        _REQ_ID, '1.0.0', 'Return the observed sample.', ((_SVC_ID, '1.1.0'),)
    )


def _scope() -> NativePreparationScope:
    return NativePreparationScope(
        base_commit='original-commit',
        change_id=_CHANGE_ID,
        decision_id='sample-decision',
        verification_revision=1,
        normative_paths=(_SPEC_FILE,),
        session_id='sample-session',
        rule_scope=_SCOPE,
        required_data=_NEEDED,
    )


class TestNativeReceipt:
    """Preserve one exact approved preparation boundary for the service."""

    @SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
    def test_tampered_file_after_validation_blocks(
        self, prepared: _PreparedRun
    ) -> None:
        """A different native file cannot reuse the original preparation proof."""
        plan, files, observed = prepared
        receipt = make_native_receipt(_scope(), _binding(), (plan,), observed, files)
        receipt.require_verification(_verification(), files)
        changed = {**files, _SPEC_FILE: b'different fixture\n'}
        with pytest.raises(
            NativeReceiptError, match='differ from validated native files'
        ):
            receipt.require_verification(_verification(), changed)

    @SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
    def test_old_cel_at_same_revision_blocks(self, prepared: _PreparedRun) -> None:
        """Changing the approved CEL cannot reuse a receipt at the same revision."""
        plan, files, observed = prepared
        receipt = make_native_receipt(_scope(), _binding(), (plan,), observed, files)
        revised = replace(
            _verification().requirement_revision, predicate_expression='true'
        )
        with pytest.raises(
            NativeReceiptError, match='differs from the approved expressions'
        ):
            receipt.require_verification(generate_verification_set(revised), files)

    @SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
    def test_incomplete_scope_never_creates_receipt(
        self, prepared: _PreparedRun
    ) -> None:
        """The receipt cannot omit an approved native document."""
        plan, _, observed = prepared
        with pytest.raises(NativeReceiptError, match='approved file scope'):
            make_native_receipt(_scope(), _binding(), (plan,), observed, plan.files)

    @pytest.mark.parametrize(
        ('scope', 'required_data'),
        [('another operation', _NEEDED), (_SCOPE, (*_NEEDED, 'meta'))],
    )
    @SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
    def test_same_revision_different_rule_blocks(
        self, prepared: _PreparedRun, scope: str, required_data: tuple[str, ...]
    ) -> None:
        """A scope or observation change means the old test is not approved."""
        _, files, _ = prepared
        receipt = _receipt(prepared)
        verification = _verification()
        assert verification.candidate is not None
        updated = replace(
            verification.candidate, scope=scope, required_data=required_data
        )
        with pytest.raises(NativeReceiptError, match='stale approved rule'):
            receipt.require_verification(
                replace(verification, candidate=updated), files
            )

    @SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
    def test_stale_run_cannot_prepare_new_input(self, prepared: _PreparedRun) -> None:
        """Reuse only results from a run of the exact generated input."""
        _, files, observed = prepared
        revised = _plan([7])
        different = {**files, **revised.files}
        with pytest.raises(
            NativeReceiptError, match='differ from the observed pytest run'
        ):
            make_native_receipt(_scope(), _binding(), (revised,), observed, different)

    @SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
    def test_pytest_run_in_other_checkout_blocks(self, tmp_path: Path) -> None:
        """A real run with the same node ID cannot prove files in another root."""
        node = 'tests/test_other_checkout.py::test_transform'
        plan = _plan([4], node)
        planned = {**plan.files, _SPEC_FILE: _NATIVE_INPUT}
        expected, actual = tmp_path / 'expected', tmp_path / 'actual'
        _write_project(expected, planned)
        _write_project(actual, {**planned, **_plan([7], node).files})
        observed = _observe(expected, actual=actual, node_id=node)
        assert [issue.reason for issue in observed.report.issues] == [
            PreparationReason.WRONG_TEST_PATH,
        ]
        with pytest.raises(
            NativeCheckBindingError, match='pytest preparation is blocked'
        ):
            make_native_receipt(_scope(), _binding(), (plan,), observed, planned)

    @SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
    def test_change_during_pytest_capture_blocks(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A successful run cannot certify files that changed before capture ended."""
        plan = _plan([4])
        files = {**plan.files, _SPEC_FILE: _NATIVE_INPUT}
        _write_project(tmp_path, files)
        monkeypatch.setenv('PYTEST_ADDOPTS', '-k no_such_receipt_test')
        monkeypatch.setenv('PYTEST_PLUGINS', 'missing_receipt_test_plugin')

        with pytest.raises(NativeReceiptError, match='files changed during the run'):
            _observe(tmp_path, change=_SPEC_FILE)

        assert (tmp_path / _SPEC_FILE).read_bytes() != _NATIVE_INPUT
        (tmp_path / _SPEC_FILE).write_bytes(_NATIVE_INPUT)
        recovered = make_native_receipt(
            _scope(), _binding(), (plan,), _observe(tmp_path), files
        )
        recovered.require_verification(_verification(), files)


class TestReceiptFileScope:
    """Keep approved input roles, generated checks and observed scope aligned."""

    @pytest.mark.parametrize('paths', [(), (_SPEC_FILE, _SPEC_FILE)])
    @SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
    def test_requires_distinct_normative_files(
        self, prepared: _PreparedRun, paths: tuple[str, ...]
    ) -> None:
        """A project must select a nonempty manifest with no repeated file roles."""
        plan, files, observed = prepared
        scope = replace(observed.scope, normative_paths=paths)
        with pytest.raises(
            NativeReceiptError, match='distinct normative project files'
        ):
            make_native_receipt(scope, _binding(), (plan,), observed, files)

    @SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
    def test_rejects_check_from_an_older_revision(self, prepared: _PreparedRun) -> None:
        """A previously generated test cannot silently stand in for the new rule."""
        plan, files, observed = prepared
        updated = replace(observed.scope, verification_revision=2)
        with pytest.raises(NativeReceiptError, match='different verification revision'):
            make_native_receipt(updated, _binding(), (plan,), observed, files)

    @SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
    def test_rejects_a_normative_and_generated_file_overlap(
        self, prepared: _PreparedRun
    ) -> None:
        """Exact bytes do not let one file occupy two roles in a receipt."""
        plan, files, observed = prepared
        scope = replace(observed.scope, normative_paths=(_SPEC_FILE, _TEST_FILE))
        with pytest.raises(
            NativeReceiptError, match='do not match the generated checks'
        ):
            make_native_receipt(scope, _binding(), (plan,), observed, files)

    @SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
    def test_rejects_edited_generated_wrapper(self, prepared: _PreparedRun) -> None:
        """A modified pytest wrapper cannot use the approved generated plan."""
        plan, files, observed = prepared
        changed = {**files, _TEST_FILE: b'def test_transform():\n    pass\n'}
        with pytest.raises(
            NativeReceiptError, match='do not match the generated checks'
        ):
            make_native_receipt(observed.scope, _binding(), (plan,), observed, changed)

    @SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
    def test_run_cannot_be_reused_in_another_session(
        self, prepared: _PreparedRun
    ) -> None:
        """Identical checked bytes do not attest a different operation session."""
        plan, files, observed = prepared
        another_session = replace(observed.scope, session_id='other-session')
        with pytest.raises(
            NativeReceiptError, match='differ from the observed pytest run'
        ):
            make_native_receipt(another_session, _binding(), (plan,), observed, files)


class TestNativeRunFailure:
    """Distinguish snapshot I/O from failures in the external runner."""

    def test_missing_root_is_a_snapshot_failure(self, tmp_path: Path) -> None:
        """A missing workspace is reported before invoking external pytest."""
        root = tmp_path / 'missing'

        def run(_plugin: PreparationPlugin) -> int:
            pytest.fail('cannot run with an unavailable root')

        with pytest.raises(NativeReceiptError, match='root') as captured:
            observe_native_run(_scope(), (_plan([4]),), root, run)

        assert isinstance(captured.value.__cause__, ValueError)
        assert isinstance(captured.value.__cause__.__cause__, FileNotFoundError)
        assert str(root) not in str(captured.value)

    @SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
    def test_project_file_removed_during_run(self, tmp_path: Path) -> None:
        """A lost project input invalidates the run even with a zero exit code."""
        plan = _plan([4])
        _write_project(tmp_path, {**plan.files, _SPEC_FILE: _NATIVE_INPUT})

        def run(_plugin: PreparationPlugin) -> int:
            (tmp_path / _SPEC_FILE).unlink()
            return 0

        with pytest.raises(NativeReceiptError, match='project file') as captured:
            observe_native_run(_scope(), (plan,), tmp_path, run)

        assert isinstance(captured.value.__cause__, ValueError)
        assert isinstance(captured.value.__cause__.__cause__, FileNotFoundError)
        assert str(tmp_path) not in str(captured.value)

    def test_unreadable_project_file_is_a_snapshot_failure(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Report a read permission failure even after a successful path check."""
        plan = _plan([4])
        _write_project(tmp_path, {**plan.files, _SPEC_FILE: _NATIVE_INPUT})
        protected = tmp_path / _SPEC_FILE
        denied = PermissionError(EACCES, 'Permission denied', str(protected))
        read_bytes = Path.read_bytes

        def read(path: Path) -> bytes:
            if path == protected:
                raise denied
            return read_bytes(path)

        monkeypatch.setattr(Path, 'read_bytes', read)
        with pytest.raises(NativeReceiptError, match='project file') as captured:
            observe_native_run(_scope(), (plan,), tmp_path, lambda _plugin: 0)

        assert isinstance(captured.value.__cause__, ValueError)
        assert captured.value.__cause__.__cause__ is denied

    def test_external_runner_keeps_its_io_error(self, tmp_path: Path) -> None:
        """A runner's missing input is not a failure of the snapshot reader."""
        plan = _plan([4])
        _write_project(tmp_path, {**plan.files, _SPEC_FILE: _NATIVE_INPUT})
        runner_config = tmp_path / 'missing-runner-config'

        def run(_plugin: PreparationPlugin) -> int:
            return len(runner_config.read_bytes())

        with pytest.raises(FileNotFoundError) as captured:
            observe_native_run(_scope(), (plan,), tmp_path, run)

        assert captured.value.filename == str(runner_config)

    @pytest.mark.parametrize(
        ('path', 'error'),
        [
            (f'./{_SPEC_FILE}', 'canonical project files'),
            (_TEST_FILE, 'files must be distinct'),
        ],
    )
    @SVCs('invariant-clarification:SVC_CORE_APP_0001.3')
    def test_invalid_manifest_is_refused_before_running(
        self, tmp_path: Path, path: str, error: str
    ) -> None:
        """Neither an alias nor a repeated role can be evaluated by the runner."""
        plan = _plan([4])
        _write_project(tmp_path, {**plan.files, _SPEC_FILE: _NATIVE_INPUT})
        scope = replace(_scope(), normative_paths=(path,))

        def run(_plugin: PreparationPlugin) -> int:
            pytest.fail('must not run with an invalid file manifest')

        with pytest.raises(NativeReceiptError, match=error):
            observe_native_run(scope, (plan,), tmp_path, run)

    @pytest.mark.parametrize('kind', ['directory', 'symlink'])
    def test_selected_file_must_be_regular_and_unaliased(
        self, tmp_path: Path, kind: str
    ) -> None:
        """Do not let a directory or another file stand in for an approved input."""
        plan = _plan([4])
        _write_project(tmp_path, {**plan.files, _SPEC_FILE: _NATIVE_INPUT})
        selected = tmp_path / _SPEC_FILE
        selected.unlink()
        if kind == 'directory':
            selected.mkdir()
        else:
            target = selected.with_name('another.yml')
            target.write_bytes(_NATIVE_INPUT)
            selected.symlink_to(target)

        def run(_plugin: PreparationPlugin) -> int:
            pytest.fail('must not run without the selected regular file')

        with pytest.raises(NativeReceiptError, match='regular project files'):
            observe_native_run(_scope(), (plan,), tmp_path, run)


class TestPublicationPreconditions:
    """Evidence validation does not substitute for authority to publish."""

    def test_builder_requires_stamp_when_selecting_authority(
        self, prepared: _PreparedRun
    ) -> None:
        """An unstamped scope cannot bind an approval, even with selected paths."""
        plan, files, observed = prepared
        with pytest.raises(NativeReceiptError, match='rule stamp'):
            make_native_receipt(
                _scope(),
                _binding(),
                (plan,),
                observed,
                files,
                authority_paths=_AUTHORITY,
            )

    def test_stamped_evidence_without_approval_cannot_publish(
        self, prepared: _PreparedRun
    ) -> None:
        """The stamp alone does not stand in for an accepted native decision."""
        plan, files, observed = prepared
        verification = _verification()
        scope = replace(_scope(), rule_stamp=native_rule_stamp(verification))
        receipt = make_native_receipt(
            scope, _binding(), (plan,), replace(observed, scope=scope), files
        )
        receipt.require_verification(verification, files)

        with pytest.raises(NativeReceiptError, match='accepted native decision'):
            receipt.require_publication(verification, files)

    def test_approval_needs_selected_stamp(self, prepared: _PreparedRun) -> None:
        """An approval cannot be reused without tying it to a selected rule."""
        _, files, _ = prepared
        receipt = replace(
            _receipt(prepared),
            approval=NativeDecisionEvidence(_AUTHORITY, '1.0.0', 'question'),
        )
        with pytest.raises(NativeReceiptError, match='rule stamp'):
            receipt.require_publication(_verification(), files)

    def test_verification_record_does_not_claim_approval(
        self, prepared: _PreparedRun
    ) -> None:
        """An unstamped receipt still records checks, but not permission to publish."""
        record = _receipt(prepared).as_record()
        assert record['checks'] == [
            {'svc_id': _SVC_ID, 'node_id': _NODE, 'outcome': 'passed'}
        ]
        assert 'native_approval' not in record
        assert 'rule_stamp' not in record

    def test_receipt_records_and_enforces_exact_approval(
        self, approved: _ApprovedReceipt
    ) -> None:
        """Intact files cannot validate a receipt claiming another accepted revision."""
        receipt, files = approved
        verification = _verification()
        assert receipt.approval is not None
        stale = replace(
            receipt, approval=replace(receipt.approval, decision_version='1.2.2')
        )
        with pytest.raises(
            NativeReceiptError, match='differs from the prepared approval'
        ):
            stale.require_publication(verification, files)
        receipt.require_publication(verification, files)
        record = receipt.as_record()
        assert record['native_approval'] == {
            'paths': {
                'qa_path': _AUTHORITY.qa_path,
                'decision_path': _AUTHORITY.decision_path,
                'tasks_path': _AUTHORITY.tasks_path,
                'requirements_path': _SPEC_FILE,
                'svc_path': _AUTHORITY.svc_path,
            },
            'decision_version': _DECISION_VERSION,
            'qa_id': _QA_ID,
        }
        assert record['rule_stamp'] == {
            'revision': 1,
            'sha256': native_rule_stamp(verification).sha256,
        }


def _receipt(prepared: _PreparedRun) -> NativePreparationReceipt:
    plan, files, observed = prepared
    return make_native_receipt(_scope(), _binding(), (plan,), observed, files)
