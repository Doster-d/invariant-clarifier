"""Exercise mutation audit recovery artifacts without running Mutmut."""

import json
from importlib import import_module
from pathlib import Path

import pytest

_SCRIPTS = Path(__file__).resolve().parents[2] / 'scripts'
_REPLACE_ERROR = 'cannot replace mutation summary'


def test_failed_replace_keeps_checkpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Leave the earlier summary readable when publishing the final report fails."""
    monkeypatch.syspath_prepend(str(_SCRIPTS))
    report = import_module('mutation_audit_results').MutationResult.from_statuses(
        {'invariant_clarification.example.x_example__mutmut_1': 'killed'}, []
    )
    report.record_run(0, set())
    report.summary.update(
        metadata_errors=[], report_errors=False, survivor_diffs_complete=False
    )
    checkpoint = dict(report.summary)
    summary_path = tmp_path / 'summary.json'
    summary_path.write_text(json.dumps(checkpoint), encoding='utf-8')
    report.summary['survivor_diffs_complete'] = True

    with monkeypatch.context() as faults:
        faults.setattr(Path, 'replace', _fail_replace)
        with pytest.raises(OSError, match=_REPLACE_ERROR):
            report.finish(tmp_path, 0, [])

    assert json.loads(summary_path.read_bytes()) == checkpoint
    assert set(tmp_path.iterdir()) == {summary_path}

    report.finish(tmp_path, 0, [])
    checkpoint['survivor_diffs_complete'] = True
    assert json.loads(summary_path.read_bytes()) == checkpoint
    assert set(tmp_path.iterdir()) == {summary_path}


def _fail_replace(source: Path, target: Path) -> Path:
    assert source.parent == target.parent
    assert source != target
    raise OSError(_REPLACE_ERROR)
