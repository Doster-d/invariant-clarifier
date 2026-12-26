"""Public metadata interface and cross-document checks for experiment bundles."""
# flake8: noqa: WPS202

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from pydantic import BaseModel

from invariant_clarification_experiments.task import (
    _bundle_models,
    _contracts,
    _manifest,
    _preparation,
    _references,
    _serialization,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

DELIVERY = _bundle_models.DELIVERY
SOURCES = _references.SOURCES
REPRODUCTION = _preparation.REPRODUCTION
OBSERVATIONS = _references.OBSERVATIONS
REFERENCE_DIR = _references.REFERENCE_DIR
EVIDENCE_DIR = _references.EVIDENCE_DIR

MetadataError = _serialization.MetadataError
Text = _contracts.Text
PathRef = _contracts.PathRef
Digest = _contracts.Digest
Argv = _contracts.Argv
IsoDate = _contracts.IsoDate
ImageRef = _contracts.ImageRef
CheckKind = _preparation.CheckKind
CheckOutcome = _preparation.CheckOutcome

Delivery = _bundle_models.Delivery
Provenance = _bundle_models.Provenance
InformationPolicy = _bundle_models.InformationPolicy
Inputs = _bundle_models.Inputs
InputFile = _bundle_models.InputFile
SourceRecord = _bundle_models.SourceRecord
Preparation = _preparation.Preparation
PreparationCheck = _preparation.PreparationCheck
Reproduction = _preparation.Reproduction
Revision = _preparation.Revision
Limits = _preparation.Limits
Source = _references.Source
Sources = _references.Sources
Premise = _references.Premise
RequirementUnit = _references.RequirementUnit
RequirementUnits = _references.RequirementUnits
ObservationRow = _references.ObservationRow


@dataclass(frozen=True, slots=True)
class Metadata:
    """Validated metadata needed by projection and integrity checking."""

    delivery: Delivery
    inputs: Inputs


_DOCUMENT_MODELS = (
    Delivery,
    Inputs,
    Preparation,
    SourceRecord,
    Sources,
    RequirementUnits,
    ObservationRow,
    Reproduction,
)


def models() -> tuple[type[BaseModel], ...]:
    """Return the top-level documents and JSON Lines item for schema export."""
    return _DOCUMENT_MODELS


def _check_delivery_source_consistency(delivery: Delivery) -> None:
    swe_clar_source = delivery.source_ref == _bundle_models.SWE_CLAR_SOURCE
    swe_clar_dataset = delivery.provenance.dataset == 'SWE-Clar'
    if swe_clar_source != swe_clar_dataset:
        _serialization.fail(
            'sample, source reference, and provenance dataset do not match'
        )
    if delivery.sample == 'method-check' and not swe_clar_source:
        _serialization.fail(
            'sample, source reference, and provenance dataset do not match'
        )
    if delivery.sample == 'synthetic' and swe_clar_source:
        _serialization.fail(
            'sample, source reference, and provenance dataset do not match'
        )


def _check_manifest_sources(manifest: _manifest.Manifest) -> None:
    if manifest.hashes.keys() >= {
        _bundle_models.SWT_BENCH_SOURCE,
        _bundle_models.SWE_CLAR_SOURCE,
    }:
        _serialization.fail('more than one source record in delivery manifest')


def _check_upstream_record(
    manifest: _manifest.Manifest,
    delivery: Delivery,
) -> None:
    record = manifest.read_json(SourceRecord, delivery.source_ref)
    detail = delivery.provenance
    if (record.dataset, record.dataset_version, record.record_id) != (
        detail.dataset,
        detail.dataset_version,
        detail.record_id,
    ):
        _serialization.fail('upstream record and delivery provenance do not match')


def _index_sources(manifest: _manifest.Manifest) -> dict[str, Source]:
    indexed = _manifest.unique_index(
        manifest.read_yaml(Sources, SOURCES).sources,
        lambda source: source.source_id,
        'source',
    )
    for source in indexed.values():
        manifest.require(source.file_ref, under=EVIDENCE_DIR)
        if source.file_ref == SOURCES:
            _serialization.fail('source index cannot be its own evidence')
    return indexed


def _check_sources(
    manifest: _manifest.Manifest,
    delivery: Delivery,
) -> dict[str, Source]:
    _check_delivery_source_consistency(delivery)
    _check_manifest_sources(manifest)
    _check_upstream_record(manifest, delivery)
    return _index_sources(manifest)


def _check_inputs(
    inputs: Inputs,
    manifest: _manifest.Manifest,
    sources: Mapping[str, Source],
) -> None:
    for entry in inputs.files:
        manifest.require(entry.source)
        if entry.sha256 != manifest.hashes[entry.source]:
            _serialization.fail('input hash does not match delivery manifest')
        if entry.source_ref not in sources:
            _serialization.fail('unresolved input source identifier')


@dataclass(frozen=True, slots=True)
class _TaskDocuments:
    preparation: Preparation
    registry: RequirementUnits
    reproduction: Reproduction

    def validate(
        self,
        manifest: _manifest.Manifest,
        sources: Mapping[str, Source],
        *,
        pilot: bool,
    ) -> None:
        preparation_checks = _preparation.PreparationChecks(manifest)
        preparation_checks.validate(self.preparation, self.reproduction)
        _references.ReferenceChecks(manifest, sources).validate(self.registry)
        if pilot:
            preparation_checks.require_ready_pilot(self.preparation, self.registry)


def _read_task_documents(
    delivery: Delivery,
    manifest: _manifest.Manifest,
) -> _TaskDocuments:
    documents = _TaskDocuments(
        manifest.read_yaml(Preparation, delivery.preparation_ref),
        manifest.read_yaml(RequirementUnits, delivery.requirement_units_ref),
        manifest.read_yaml(Reproduction, REPRODUCTION),
    )
    if not (
        delivery.task_id
        == documents.preparation.task_id
        == documents.registry.task_id
        == documents.reproduction.task_id
    ):
        _serialization.fail('task identifier disagreement between metadata documents')
    return documents


def read_metadata(read: _manifest.Reader) -> Metadata:
    """Validate metadata and links without opening arbitrary paths or executing data."""
    delivery = _manifest.typed(Delivery, _serialization.load_json(read(DELIVERY)))
    manifest = _manifest.Manifest(delivery.manifest, read)
    if DELIVERY in delivery.manifest:
        _serialization.fail('delivery manifest cannot contain itself')
    manifest.require(delivery.harbor_ref)
    inputs = manifest.read_yaml(Inputs, delivery.input_ref)
    documents = _read_task_documents(delivery, manifest)
    sources = _check_sources(manifest, delivery)
    _check_inputs(inputs, manifest, sources)
    documents.validate(manifest, sources, pilot=delivery.sample == 'pilot')
    return Metadata(delivery=delivery, inputs=inputs)
