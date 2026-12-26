"""Exercise the commit point of a staged role projection."""

import shutil
from pathlib import Path

import pytest

from invariant_clarification_experiments.task.files import load_bundle, project
from invariant_clarification_experiments.task.inventory import BundleError

_FIXTURE = Path(__file__).resolve().parents[1] / 'fixtures' / 'experiment_task'


def test_changed_file_aborts_staged_projection(tmp_path: Path) -> None:
    """A copy that fails the final digest check never appears at the destination."""
    root = shutil.copytree(_FIXTURE, tmp_path / 'bundle')
    checked = load_bundle(root)
    (root / 'harbor/environment/workspace/context.txt').write_bytes(b'changed\n')
    destination = tmp_path / 'output'
    with pytest.raises(BundleError, match='changed-during-projection'):
        project(checked, 'agent', destination)
    assert tuple(tmp_path.iterdir()) == (root,)
