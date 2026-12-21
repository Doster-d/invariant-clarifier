"""Compare persisted snapshots without restoring sessions or evaluating rules."""

import json
from collections.abc import Mapping
from typing import Literal

from invariant_clarification.domain.enums import PropertyStatus
from invariant_clarification.domain.errors import StoredStateError, fail
from invariant_clarification.domain.frozen import same_json
from invariant_clarification.domain.types import JsonObject, is_json_array

INVALID_SESSION = 'invalid stored session snapshot'
DECODE_ERRORS = (KeyError, RecursionError, TypeError, ValueError)
_STATUS = 'status'
_OPEN = 'open'
_PROPERTY = 'property_spec'
_PROPERTY_BINDING = ('property_id', 'description', 'required_data')
_HISTORY_FIELDS = (
    ('questions', _OPEN),
    ('candidates', _STATUS),
    ('decisions', None),
    ('approvals', None),
)


def decode_object(snapshot: str, message: str) -> dict[str, object]:
    """Decode the JSON object without restoring its domain models."""
    try:
        decoded = json.loads(snapshot)
    except DECODE_ERRORS as error:
        raise StoredStateError(message) from error
    if not isinstance(decoded, dict):
        fail(StoredStateError, message)
    return decoded


def decode_artifacts(snapshot: str, revision: int) -> dict[str, object]:
    """Decode artifact state with the revision from its stored row."""
    artifacts = decode_object(snapshot, 'invalid stored artifact snapshot')
    artifacts['revision'] = revision
    return artifacts


def matches_session_snapshot(
    stored: str,
    snapshot: str,
    *,
    mode: Literal['session-revision', 'bound-intent', 'exact'],
) -> bool:
    """Match exact bytes or, where allowed, two omitted empty history fields."""
    if stored == snapshot:
        return True
    if mode == 'exact':
        return False
    try:
        legacy = decode_object(stored, INVALID_SESSION)
    except StoredStateError:
        # A malformed journal snapshot is still a conflicting intent.
        if mode == 'bound-intent':
            return False
        raise
    if 'evaluated_observations' in legacy and 'source_references' in legacy:
        return False
    legacy.setdefault('evaluated_observations', [])
    legacy.setdefault('source_references', [])
    return json.dumps(legacy, sort_keys=True) == snapshot


def extends_history(snapshot: str, revision: int, incoming: JsonObject) -> bool:
    """Check stable bindings and immutable evidence against the saved head."""
    previous = decode_object(snapshot, INVALID_SESSION)
    if not same_json(previous.get('session_id'), incoming.get('session_id')) or (
        not same_json(previous.get('revision'), revision)
    ):
        fail(StoredStateError, INVALID_SESSION)
    binding = previous.get(_PROPERTY)
    incoming_binding = incoming.get(_PROPERTY)
    if not isinstance(binding, dict) or not isinstance(incoming_binding, Mapping):
        fail(StoredStateError, INVALID_SESSION)
    return (
        same_json(previous.get('project_id'), incoming.get('project_id'))
        and all(
            same_json(binding.get(field), incoming_binding.get(field))
            for field in _PROPERTY_BINDING
        )
        and all(
            _keeps_prefix(previous.get(field), incoming.get(field), mutable=mutable)
            for field, mutable in _HISTORY_FIELDS
        )
    )


def _keeps_prefix(previous: object, incoming: object, *, mutable: str | None) -> bool:
    if not is_json_array(previous) or not is_json_array(incoming):
        return False
    return len(previous) <= len(incoming) and all(
        _same_record(saved, proposed, mutable=mutable)
        for saved, proposed in zip(previous, incoming, strict=False)
    )


def _same_record(previous: object, incoming: object, *, mutable: str | None) -> bool:
    if not isinstance(previous, dict):
        return False
    _apply_legacy_defaults(previous, mutable=mutable)
    if mutable is None:
        return same_json(previous, incoming)
    if not isinstance(incoming, Mapping):
        return False
    previous.pop(mutable, None)
    return same_json(
        previous,
        {key: member for key, member in incoming.items() if key != mutable},
    )


def _apply_legacy_defaults(previous: dict[str, object], *, mutable: str | None) -> None:
    # Match the defaults of the read codec on this disposable decoded payload.
    if 'answer' in previous and previous.get('proposed_candidate_id') is None:
        previous.pop('proposed_candidate_id', None)
    evaluations = previous.get('evaluations')
    if mutable == _OPEN and isinstance(evaluations, list):
        for entry in evaluations:
            if isinstance(entry, dict):
                entry.setdefault('diagnostics', [])
                entry.setdefault('applicable', None)
                entry.setdefault('sufficient', None)
    context = previous.get(_PROPERTY)
    if isinstance(context, dict):
        context.setdefault(_STATUS, PropertyStatus.OPEN.value)
