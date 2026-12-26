"""Delivery, projection inputs, and upstream provenance documents."""

from typing import Literal

from pydantic import JsonValue, PositiveInt

from invariant_clarification_experiments.task._contracts import (
    ClosedModel,
    Digest,
    PathRef,
    TaskDocument,
    Text,
    Versioned,
)

DELIVERY = 'delivery_contract.json'
SWT_BENCH_SOURCE = 'source/swt-bench.json'
SWE_CLAR_SOURCE = 'source/swe-clar.json'


class Provenance(ClosedModel):
    """Identity of the protected upstream record."""

    dataset: Text
    dataset_version: Text
    record_id: Text


class InformationPolicy(ClosedModel):
    """Fixed role boundaries; there is no policy override in the bundle."""

    agent: Literal['allowlist']
    developer: Literal['card-only']
    evaluator: Literal['full-bundle']
    agent_private_materials: Literal['deny']


class Delivery(TaskDocument):
    """Bundle identity, fixed entry points, and content hashes."""

    contract_version: Literal['1.0']
    task_version: PositiveInt
    sample: Literal['pilot', 'main', 'synthetic', 'method-check']
    provenance: Provenance
    input_ref: Literal['input.yaml']
    preparation_ref: Literal['preparation.yaml']
    source_ref: Literal['source/swt-bench.json', 'source/swe-clar.json']
    harbor_ref: Literal['harbor/task.toml']
    requirement_units_ref: Literal['harbor/tests/requirement_units.yaml']
    information_policy: InformationPolicy
    manifest: dict[PathRef, Digest]


class InputFile(ClosedModel):
    """A single allowlisted agent input and its destination."""

    source: PathRef
    destination: PathRef
    source_ref: Text
    sha256: Digest


class Inputs(Versioned):
    """Closed list of files eligible for agent projection."""

    files: list[InputFile]


class SourceRecord(Versioned):
    """Dataset-neutral envelope carrying the untouched upstream JSON record."""

    record_id: Text
    dataset: Text
    dataset_version: Text
    project: Text
    payload: dict[str, JsonValue]
