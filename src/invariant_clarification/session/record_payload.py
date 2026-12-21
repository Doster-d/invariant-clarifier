"""Shared codecs for fields repeated across session records."""

from collections.abc import Mapping, Sequence
from typing import NamedTuple, cast

from invariant_clarification.domain.errors import fail
from invariant_clarification.domain.evaluation import Evaluation
from invariant_clarification.domain.observation import Observation
from invariant_clarification.domain.types import JsonObject, JsonValue, is_json_array

EVALUATIONS_KEY = 'evaluations'
OBSERVATION_KEY = 'observation'
SCORE_KEY = 'score'


class EvaluationPayload(NamedTuple):
    """Fields shared by evaluated observations and selected questions."""

    observation: Observation
    evaluations: tuple[Evaluation, ...]


def as_object(candidate: object) -> JsonObject:
    """Require a JSON object at the snapshot boundary."""
    if not isinstance(candidate, Mapping):
        fail(TypeError, 'object required')
    return cast(JsonObject, candidate)


def typed_tuple[Entry](
    candidate: object,
    name: str,
    item_type: type[Entry],
) -> tuple[Entry, ...]:
    """Accept an ordered sequence of the requested type, without reordering."""
    diagnostic = f'{name} sequence required'
    if not is_json_array(candidate):
        fail(TypeError, diagnostic)
    entries = tuple(candidate)
    if not all(isinstance(entry, item_type) for entry in entries):
        fail(TypeError, diagnostic)
    return cast(tuple[Entry, ...], entries)


def encode_evaluation_payload(
    payload: dict[str, JsonValue],
    observation: Observation,
    evaluations: tuple[Evaluation, ...],
    score: int,
) -> dict[str, JsonValue]:
    """Append the shared fields in their existing flat snapshot order."""
    payload[OBSERVATION_KEY] = observation.to_dict()
    payload[EVALUATIONS_KEY] = [entry.to_dict() for entry in evaluations]
    payload[SCORE_KEY] = score
    return payload


def evaluation_entries(source: JsonObject) -> Sequence[JsonValue]:
    """Check the evaluation list before validating record-specific fields."""
    entries = source.get(EVALUATIONS_KEY)
    if not is_json_array(entries):
        fail(TypeError, f'{EVALUATIONS_KEY} list required')
    return cast(Sequence[JsonValue], entries)


def decode_evaluation_payload(
    source: JsonObject,
    entries: Sequence[JsonValue],
) -> EvaluationPayload:
    """Decode the observation and evaluations in snapshot order."""
    return EvaluationPayload(
        Observation.from_dict(as_object(source.get(OBSERVATION_KEY))),
        tuple(Evaluation.from_dict(as_object(entry)) for entry in entries),
    )
