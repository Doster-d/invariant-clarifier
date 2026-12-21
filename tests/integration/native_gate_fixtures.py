"""Prepare native evidence against a disposable Git and pytest workspace."""

import json
from dataclasses import dataclass
from itertools import chain
from pathlib import Path

import pytest
from tests.integration import native_gate_example as example
from tests.integration import native_pytest_runner, workspace_fixtures
from tests.integration.reqstool_fixtures import export_reqstool_registry

from invariant_clarification import GeneratedVerificationSet
from invariant_clarification.native_preparation import decision_binding, receipt
from invariant_clarification.reqstool_binding import (
    ReqstoolBinding,
    resolve_reqstool_binding,
)
from invariant_clarification.service import LocalVerificationService, artifacts, models


@dataclass(frozen=True, slots=True)
class Preparation:
    """The observed receipt, edits and source revision of one native preparation."""

    service: LocalVerificationService
    approved: models.StateResponse
    receipt: receipt.NativePreparationReceipt
    edits: tuple[artifacts.NativeArtifactEdit, ...]

    def publish(self) -> models.StateResponse:
        """Publish the exact preparation against its source session revision."""
        return self.service.publish_native_preparation(
            self.receipt, self.edits, expected_revision=self.approved.session_revision
        )


@pytest.fixture
def preparation(workspace: workspace_fixtures.Workspace, tmp_path: Path) -> Preparation:
    """Prepare native evidence without a Reqstool runtime dependency."""
    target = tmp_path / 'pytest-sandbox'
    example.install_files(target, example.REGISTRY_FILES)
    return _prepare(workspace, target, example.BINDING)


@pytest.fixture
def reqstool_preparation(
    workspace: workspace_fixtures.Workspace, tmp_path: Path
) -> Preparation:
    """Prepare native evidence using a real Reqstool registry export."""
    target = tmp_path / 'pytest-sandbox'
    example.install_files(target, example.REGISTRY_FILES)
    binding = resolve_reqstool_binding(
        json.loads(export_reqstool_registry(target)), example.REQUIREMENT_ID
    )
    return _prepare(workspace, target, binding)


def _prepare(
    workspace: workspace_fixtures.Workspace, target: Path, binding: ReqstoolBinding
) -> Preparation:
    _commit_baseline(workspace)
    service = workspace.service()
    approved = service.start_native_preparation(
        expected_revision=workspace_fixtures.approve_rule(service).session_revision
    )
    observed, edits = _capture(
        target, workspace, approved, service.native_verification_set(binding), binding
    )
    return Preparation(service, approved, observed, edits)


def _commit_baseline(workspace: workspace_fixtures.Workspace) -> None:
    (workspace.root / example.TARGET_PATH).write_bytes(example.TARGET_SOURCE)
    (workspace.root / example.CASE_PATH).write_bytes(example.CASES_BLOB)
    paths = (example.TARGET_PATH, example.CASE_PATH)
    workspace.git('add', '--', *paths)
    workspace.git('commit', '--quiet', '-m', 'chore: target baseline', '--', *paths)


def _capture(
    target: Path,
    workspace: workspace_fixtures.Workspace,
    approved: models.StateResponse,
    verification: GeneratedVerificationSet,
    binding: ReqstoolBinding,
) -> tuple[receipt.NativePreparationReceipt, tuple[artifacts.NativeArtifactEdit, ...]]:
    plans = example.build_plans(verification)
    stamp = decision_binding.native_rule_stamp(verification)
    files = example.normative_files(binding, stamp)
    scope = receipt.NativePreparationScope(
        workspace.head,
        example.CHANGE_ID,
        example.DECISION_ID,
        approved.verification_set.revision,
        (*example.REGISTRY_FILES, *files),
        approved.session_id,
        plans[0].rule_scope,
        plans[0].required_data,
        rule_stamp=stamp,
    )
    files.update(chain.from_iterable(plan.files.items() for plan in plans))
    example.install_files(
        target,
        {
            **files,
            example.TARGET_PATH: example.TARGET_SOURCE,
            'pytest.ini': b'[pytest]\n',
        },
    )
    return native_pytest_runner.observe(
        target, scope, plans, binding, example.AUTHORITY
    ), _native_edits(files)


def _native_edits(files: dict[str, bytes]) -> tuple[artifacts.NativeArtifactEdit, ...]:
    return tuple(
        artifacts.NativeArtifactEdit(
            path, example.CASES_BLOB if path == example.CASE_PATH else None, blob
        )
        for path, blob in chain(example.REGISTRY_FILES.items(), files.items())
    )
