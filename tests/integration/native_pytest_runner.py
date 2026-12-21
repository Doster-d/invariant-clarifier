"""Capture real pytest evidence in an isolated target process and read its receipt."""

import json
import os
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path
from types import MappingProxyType

import pytest

from invariant_clarification.atdd_preparation import ExpectedCheck, NodeOutcome
from invariant_clarification.native_preparation import (
    check_binding,
    check_generation,
    decision_binding,
    receipt,
)
from invariant_clarification.reqstool_binding import ReqstoolBinding

_RUN_TIMEOUT = 15


def observe(
    root: Path,
    scope: receipt.NativePreparationScope,
    plans: tuple[check_generation.NativeCheckPlan, ...],
    binding: ReqstoolBinding,
    authority: decision_binding.NativeAuthorityPaths,
) -> receipt.NativePreparationReceipt:
    """Observe generated checks against the target's actual return values."""
    manifest = json.dumps(
        {
            'scope': asdict(scope),
            'binding': asdict(binding),
            'plans': [
                {
                    'svc_id': plan.goal.svc_id,
                    'check': asdict(plan.goal.check),
                    'generated_paths': list(plan.files),
                }
                for plan in plans
            ],
            'authority_paths': asdict(authority),
        },
    )
    completed = subprocess.run(  # noqa: S603
        [sys.executable, str(Path(__file__).resolve()), manifest],
        cwd=root,
        env=_environment(),
        capture_output=True,
        check=False,
        text=True,
        timeout=_RUN_TIMEOUT,
    )
    assert completed.returncode == 0, completed.stderr or completed.stdout
    raw = json.loads(completed.stdout.splitlines()[-1])
    return _restore_receipt(raw, root, scope, binding, authority)


def _environment() -> dict[str, str]:
    env = {
        key: inherited
        for key, inherited in os.environ.items()
        if key not in {'PYTEST_ADDOPTS', 'PYTEST_PLUGINS'}
    }
    env['PYTEST_DISABLE_PLUGIN_AUTOLOAD'] = '1'
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    return env


def _restore_receipt(
    raw: dict,
    root: Path,
    scope: receipt.NativePreparationScope,
    binding: ReqstoolBinding,
    authority: decision_binding.NativeAuthorityPaths,
) -> receipt.NativePreparationReceipt:
    assert scope.rule_stamp is not None
    restored = receipt.NativePreparationReceipt(
        scope=scope,
        requirement=binding,
        checks=tuple(
            check_binding.NativeCaseResult(
                row['svc_id'],
                row['svc_revision'],
                row['node_id'],
                NodeOutcome(row['outcome']),
            )
            for row in raw['cases']
        ),
        validated_files=tuple(sorted(raw['receipt']['validated_files'].items())),
        approval=decision_binding.bind_native_decision(
            scope.decision_id,
            scope.change_id,
            binding,
            authority,
            {path: (root / path).read_bytes() for path in scope.normative_paths},
            rule_stamp=scope.rule_stamp,
        ),
    )
    assert restored.as_record() == raw['receipt']
    return restored


def _plan(
    entry: dict,
    scope: receipt.NativePreparationScope,
    binding: ReqstoolBinding,
) -> check_generation.NativeCheckPlan:
    return check_generation.NativeCheckPlan(
        check_binding.NativeCaseCheck(entry['svc_id'], ExpectedCheck(**entry['check'])),
        binding.requirement_id,
        scope.verification_revision,
        scope.rule_scope,
        scope.required_data,
        MappingProxyType(
            {path: Path(path).read_bytes() for path in entry['generated_paths']}
        ),
    )


def _capture(
    scope: receipt.NativePreparationScope,
    binding: ReqstoolBinding,
    plans: tuple[check_generation.NativeCheckPlan, ...],
    authority: decision_binding.NativeAuthorityPaths,
) -> receipt.NativePreparationReceipt:
    nodes = tuple(plan.goal.check.node_id for plan in plans)
    files = {path: Path(path).read_bytes() for path in scope.normative_paths}
    for plan in plans:
        files.update(plan.files)
    observed = receipt.observe_native_run(
        scope,
        plans,
        Path.cwd(),
        lambda plugin: pytest.main(
            ['-q', '-p', 'no:cacheprovider', '--', *nodes], plugins=[plugin]
        ),
    )
    assert observed.report.exit_code == 1, observed.report
    return receipt.make_native_receipt(
        scope, binding, plans, observed, files, authority_paths=authority
    )


def _read_binding(fields: dict) -> ReqstoolBinding:
    fields['svc_revisions'] = tuple(map(tuple, fields['svc_revisions']))
    return ReqstoolBinding(**fields)


def _main(manifest: str) -> None:
    sys.path.insert(0, str(Path.cwd()))
    raw = json.loads(manifest)
    scope_args = raw['scope']
    scope_args['normative_paths'] = tuple(scope_args['normative_paths'])
    scope_args['required_data'] = tuple(scope_args['required_data'])
    scope_args['rule_stamp'] = decision_binding.NativeRuleStamp(
        **scope_args['rule_stamp']
    )
    scope = receipt.NativePreparationScope(**scope_args)
    binding = _read_binding(raw['binding'])
    captured = _capture(
        scope,
        binding,
        tuple(_plan(entry, scope, binding) for entry in raw['plans']),
        decision_binding.NativeAuthorityPaths(**raw['authority_paths']),
    )
    sys.stdout.write(
        json.dumps(
            {
                'receipt': captured.as_record(),
                'cases': [asdict(check) for check in captured.checks],
            },
        )
    )


if __name__ == '__main__':
    _main(sys.argv[1])
