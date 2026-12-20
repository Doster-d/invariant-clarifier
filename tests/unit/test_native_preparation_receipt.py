# flake8: noqa: WPS202
"""Bind external preparation to the same checked files and approved CEL."""

from dataclasses import replace
from pathlib import Path

import pytest

from invariant_clarification import (
    GeneratedVerificationSet,
    Observation,
    RequirementRevision,
    generate_verification_set,
)
from invariant_clarification.atdd_preparation import ExpectedCheck, PreparationPlugin
from invariant_clarification.native_check_binding import (
    NativeCaseCheck,
    NativeCheckBindingError,
)
from invariant_clarification.native_check_generation import (
    NativeCheckPlan,
    PythonReturnTarget,
    generate_native_check,
)
from invariant_clarification.native_preparation_receipt import (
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
_NODE = 'tests/test_target.py::test_transform'
_SPEC_FILE = 'docs/reqstool/requirements.yml'
_TARGET = PythonReturnTarget('receipt_sample_target', 'transform')
_NEEDED = ('input', 'result')
_SCOPE = 'one operation'
type _PreparedRun = tuple[NativeCheckPlan, dict[str, bytes], NativeRunEvidence]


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


def _pytest(plugin: PreparationPlugin, node_id: str = _NODE) -> int:
    options = [
        node_id,
        '--rootdir=.',
        '-c',
        '/dev/null',
        '-q',
        '-p',
        'no:cacheprovider',
    ]
    return pytest.main(options, plugins=[plugin])


@pytest.fixture(scope='module')
def prepared(tmp_path_factory: pytest.TempPathFactory) -> _PreparedRun:
    """Run actual generated pytest against the smallest viable target."""
    project = tmp_path_factory.mktemp('receipt-target')
    plan = _plan([4])
    files = {**plan.files, _SPEC_FILE: b'native input fixture\n'}
    _write_project(project, files)
    with pytest.MonkeyPatch.context() as patch:
        patch.chdir(project)
        patch.syspath_prepend(str(project))
        patch.setenv('PYTEST_DISABLE_PLUGIN_AUTOLOAD', '1')
        observed = observe_native_run(_scope(), (plan,), project, _pytest)
    return plan, files, observed


def _write_project(project: Path, files: dict[str, bytes]) -> None:
    for path, blob in files.items():
        target = project / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(blob)
    target_file = project / 'receipt_sample_target.py'
    target_file.write_text('def transform(sequence):\n    return list(sequence)\n')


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
        change_id='sample-change',
        decision_id='sample-decision',
        verification_revision=1,
        normative_paths=(_SPEC_FILE,),
        session_id='sample-session',
        rule_scope=_SCOPE,
        required_data=_NEEDED,
    )


class TestNativeReceipt:
    """Preserve one exact approved preparation boundary for the service."""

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

    def test_stale_run_cannot_prepare_new_input(self, prepared: _PreparedRun) -> None:
        """Reuse only results from a run of the exact generated input."""
        _, files, observed = prepared
        revised = _plan([7])
        different = {**files, **revised.files}
        with pytest.raises(
            NativeReceiptError, match='differ from the observed pytest run'
        ):
            make_native_receipt(_scope(), _binding(), (revised,), observed, different)

    def test_pytest_run_in_other_checkout_blocks(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A real run with the same node ID cannot prove files in another root."""
        node = 'tests/test_other_checkout.py::test_transform'
        plan = _plan([4], node)
        planned = {**plan.files, _SPEC_FILE: b'native input fixture\n'}
        expected, actual = tmp_path / 'expected', tmp_path / 'actual'
        _write_project(expected, planned)
        _write_project(actual, {**planned, **_plan([7], node).files})
        monkeypatch.chdir(actual)
        monkeypatch.syspath_prepend(str(actual))
        monkeypatch.setenv('PYTEST_DISABLE_PLUGIN_AUTOLOAD', '1')
        observed = observe_native_run(
            _scope(), (plan,), expected, lambda plugin: _pytest(plugin, node)
        )
        with pytest.raises(
            NativeCheckBindingError, match='pytest preparation is blocked'
        ):
            make_native_receipt(_scope(), _binding(), (plan,), observed, planned)


def _receipt(prepared: _PreparedRun) -> NativePreparationReceipt:
    plan, files, observed = prepared
    return make_native_receipt(_scope(), _binding(), (plan,), observed, files)
