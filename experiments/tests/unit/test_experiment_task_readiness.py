"""Check readiness record structure without inferring actual pilot readiness."""
# flake8: noqa: WPS300

import json
from collections.abc import Callable
from functools import partial

import pytest

from invariant_clarification_experiments.task.metadata import (
    MetadataError,
    read_metadata,
)

from .experiment_task_fixtures import (
    DELIVERY,
    PREPARATION,
    RULE,
    encode,
    make_packet,
    record_ready_checks,
)

_CHECKS = 'checks'
_TEST_FAILURE = 'test-failure'
_SHELL_SIGKILL = 137

type _Check = dict[str, object]
type _Preparation = dict[str, list[_Check]]
type _Mutation = Callable[[_Preparation], None]


def test_accepts_ready_metadata_with_traces() -> None:
    """A complete pilot record passes structural checks."""
    packet = _pilot_with_checks()
    metadata = read_metadata(packet.__getitem__)
    assert metadata.inputs.files[0].destination == 'example.txt'


def _pilot_with_checks() -> dict[str, bytes]:
    packet = make_packet()
    record_ready_checks(packet, _TEST_FAILURE)
    delivery = json.loads(packet[DELIVERY])
    delivery['sample'] = 'pilot'
    packet[DELIVERY] = encode(delivery)
    return packet


@pytest.mark.parametrize(
    ('outcome', 'trace', 'reason'),
    [
        (_TEST_FAILURE, b' \n', 'nonempty check evidence'),
        ('error', b'synthetic technical failure log', 'fail-to-pass traces'),
    ],
)
def test_ready_rejects_inadequate_traces(
    outcome: str, trace: bytes, reason: str
) -> None:
    """A missing trace or technical failure cannot count as reproduction."""
    packet = make_packet()
    log_path = record_ready_checks(packet, outcome)
    packet[log_path] = trace
    with pytest.raises(MetadataError, match=reason):
        read_metadata(packet.__getitem__)


def _signal_baseline_target(preparation: _Preparation, exit_code: int) -> None:
    target = next(
        check for check in preparation[_CHECKS] if check['kind'] == 'baseline_target'
    )
    target['exit_code'] = exit_code


@pytest.mark.parametrize(
    ('change', 'reason'),
    [
        (lambda doc: doc[_CHECKS].append(doc[_CHECKS][0]), 'duplicate readiness check'),
        (
            partial(_signal_baseline_target, exit_code=-1),
            'invalid preparation check record',
        ),
        (
            partial(_signal_baseline_target, exit_code=_SHELL_SIGKILL),
            'invalid preparation check record',
        ),
    ],
)
def test_ready_rejects_invalid_check_records(
    change: _Mutation,
    reason: str,
) -> None:
    """Order conflicts and signaled exits cannot be primary check evidence."""
    packet = _pilot_with_checks()
    preparation = json.loads(packet[PREPARATION])
    change(preparation)
    packet[PREPARATION] = encode(preparation)
    with pytest.raises(MetadataError, match=reason):
        read_metadata(packet.__getitem__)


@pytest.mark.parametrize('missing', ['ambiguity', 'normative rule'])
def test_ready_pilot_requires_context(missing: str) -> None:
    """Ready pilot records need both ambiguity and retained normative rules."""
    packet = _pilot_with_checks()
    if missing == 'ambiguity':
        preparation = json.loads(packet[PREPARATION])
        preparation['ambiguity'] = None
        packet[PREPARATION] = encode(preparation)
    else:
        packet[RULE] = b'\n'
    with pytest.raises(MetadataError, match=missing):
        read_metadata(packet.__getitem__)
