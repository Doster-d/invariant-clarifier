# flake8: noqa: WPS202, WPS204, WPS226
"""Exercise the local experiment-task metadata contract with synthetic bytes."""

import json
from collections.abc import Callable

import pytest

from invariant_clarification_experiments.task.metadata import (
    MetadataError,
    read_metadata,
)

from .experiment_task_fixtures import (
    DELIVERY,
    DIGEST,
    OBSERVATIONS,
    OTHER_DIGEST,
    PRIVATE,
    RU,
    encode,
    make_packet,
)

INPUT = 'input.yaml'
REPRODUCTION = 'harbor/tests/reproduction.yaml'
UNITS = 'units'
SHAPE = 'harbor/tests/reference/shape.json'
_BARE_DIGEST = DIGEST.removeprefix('sha256:')
_UPPER_DIGEST = f'sha256:{_BARE_DIGEST.upper()}'
_HARBOR_TASK = 'harbor/task.toml'
_MANIFEST_FIELD = 'manifest'
_SWT_BENCH_SOURCE = 'source/swt-bench.json'
_SWE_CLAR_SOURCE = 'source/swe-clar.json'
_SWE_CLAR_DATASET = 'SWE-Clar'
_METHOD_CHECK = 'method-check'
_DATASET = 'dataset'


def test_accepts_local_schema_reference() -> None:
    """A mandatory RU can have one applicable observation with a defined F."""
    packet = make_packet()
    metadata = read_metadata(packet.__getitem__)
    assert metadata.inputs.files[0].destination == 'example.txt'


@pytest.mark.parametrize(
    ('sample', 'source_ref', 'dataset', 'mismatch'),
    [
        (_METHOD_CHECK, _SWT_BENCH_SOURCE, _SWE_CLAR_DATASET, None),
        (_METHOD_CHECK, _SWE_CLAR_SOURCE, 'synthetic', None),
        ('synthetic', _SWE_CLAR_SOURCE, 'synthetic', None),
        ('main', _SWT_BENCH_SOURCE, _SWE_CLAR_DATASET, None),
        (_METHOD_CHECK, _SWE_CLAR_SOURCE, _SWE_CLAR_DATASET, 'record_id'),
        (_METHOD_CHECK, _SWE_CLAR_SOURCE, _SWE_CLAR_DATASET, _DATASET),
        (_METHOD_CHECK, _SWE_CLAR_SOURCE, _SWE_CLAR_DATASET, 'dataset_version'),
    ],
)
def test_rejects_mismatched_source(
    sample: str, source_ref: str, dataset: str, mismatch: str | None
) -> None:
    """Reject inconsistent sample, source path or upstream record identity."""
    packet = make_packet()
    delivery = json.loads(packet[DELIVERY])
    record = json.loads(packet.pop(_SWT_BENCH_SOURCE))
    delivery.update(sample=sample, source_ref=source_ref)
    delivery['provenance'][_DATASET] = dataset
    hashes = delivery[_MANIFEST_FIELD]
    hashes[source_ref] = hashes.pop(_SWT_BENCH_SOURCE)
    record[_DATASET] = dataset
    if mismatch is not None:
        record[mismatch] = PRIVATE
    packet[source_ref] = encode(record)
    packet[DELIVERY] = encode(delivery)
    reason = 'provenance do not match' if mismatch else r'sample.*source.*provenance'
    with pytest.raises(MetadataError, match=reason):
        read_metadata(packet.__getitem__)


@pytest.mark.parametrize('sample', ['pilot', 'main'])
def test_accepts_pinned_swe_clar_bundle(sample: str) -> None:
    """Pilot and main bundles may pin a non-synthetic SWE-Clar record."""
    packet = make_packet()
    delivery = json.loads(packet[DELIVERY])
    record = json.loads(packet.pop(_SWT_BENCH_SOURCE))
    delivery.update(sample=sample, source_ref=_SWE_CLAR_SOURCE)
    delivery['provenance'].update(
        dataset=_SWE_CLAR_DATASET,
        dataset_version='one',
        record_id='SWE-R',
    )
    record.update(dataset=_SWE_CLAR_DATASET, record_id='SWE-R', project='swe-clar')
    packet[_SWE_CLAR_SOURCE] = encode(record)
    delivery[_MANIFEST_FIELD][_SWE_CLAR_SOURCE] = delivery[_MANIFEST_FIELD].pop(
        _SWT_BENCH_SOURCE
    )
    packet[DELIVERY] = encode(delivery)

    read_metadata(packet.__getitem__)


def test_rejects_synthetic_swe_clar_bundle() -> None:
    """Synthetic bundles cannot use the SWE-Clar source."""
    packet = make_packet()
    delivery = json.loads(packet[DELIVERY])
    record = json.loads(packet.pop(_SWT_BENCH_SOURCE))
    delivery.update(sample='synthetic', source_ref=_SWE_CLAR_SOURCE)
    delivery['provenance']['dataset'] = _SWE_CLAR_DATASET
    record['dataset'] = _SWE_CLAR_DATASET
    packet[_SWE_CLAR_SOURCE] = encode(record)
    delivery[_MANIFEST_FIELD][_SWE_CLAR_SOURCE] = delivery[_MANIFEST_FIELD].pop(
        _SWT_BENCH_SOURCE
    )
    packet[DELIVERY] = encode(delivery)

    with pytest.raises(MetadataError, match=r'sample.*source.*provenance'):
        read_metadata(packet.__getitem__)


@pytest.mark.parametrize('sources', [(), (_SWT_BENCH_SOURCE, _SWE_CLAR_SOURCE)])
def test_requires_exactly_one_manifested_source(sources: tuple[str, ...]) -> None:
    """A missing or competing record cannot be resolved by the delivery reference."""
    packet = make_packet()
    delivery = json.loads(packet[DELIVERY])
    record = packet.pop(_SWT_BENCH_SOURCE)
    delivery[_MANIFEST_FIELD].pop(_SWT_BENCH_SOURCE)
    for path in sources:
        packet[path] = record
        delivery[_MANIFEST_FIELD][path] = DIGEST
    packet[DELIVERY] = encode(delivery)
    with pytest.raises(MetadataError, match='manifest'):
        read_metadata(packet.__getitem__)


@pytest.mark.parametrize(
    ('path', 'change'),
    [
        (DELIVERY, lambda doc: doc.update(contract_version='2.0')),
        (DELIVERY, lambda doc: doc.update(task_version=True)),
        (INPUT, lambda doc: doc['files'][0].update(source_ref=PRIVATE)),
        (INPUT, lambda doc: doc['files'][0].update(sha256=OTHER_DIGEST)),
        (
            DELIVERY,
            lambda doc: doc[_MANIFEST_FIELD].update({_HARBOR_TASK: _BARE_DIGEST}),
        ),
        (
            DELIVERY,
            lambda doc: doc[_MANIFEST_FIELD].update({_HARBOR_TASK: _UPPER_DIGEST}),
        ),
        (_SWT_BENCH_SOURCE, lambda doc: doc.update(record_id=PRIVATE)),
        ('preparation.yaml', lambda doc: doc.update(status='ready')),
        (RU, lambda doc: doc[UNITS].append(doc[UNITS][0])),
        (RU, lambda doc: doc[UNITS][0].update(mandatory=False)),
        (RU, lambda doc: doc[UNITS][0].update(observation_refs=[])),
        (OBSERVATIONS, lambda doc: doc.update(gold_verdict='NA')),
        (OBSERVATIONS, lambda doc: doc.update(basis_ref=PRIVATE)),
        (OBSERVATIONS, lambda doc: doc['observation'].update(input='2')),
        (REPRODUCTION, lambda doc: doc['limits'].update(network=0)),
        (REPRODUCTION, lambda doc: doc['limits'].update(network=True)),
        (
            'harbor/tests/reference/scope.json',
            lambda doc: doc.update({'$schema': 'https://invalid.example/schema'}),
        ),
        (SHAPE, lambda doc: doc['$defs'].update(unused={'$ref': '#/$defs/missing'})),
        (
            SHAPE,
            lambda doc: doc['$defs'].update(unused={'$ref': 'https://invalid.example'}),
        ),
        (SHAPE, lambda doc: doc['$defs'].update(unused={'$dynamicRef': '#anchor'})),
        (SHAPE, lambda doc: doc.update(pattern='a{999999999999999999999999}')),
    ],
)
def test_invalid_metadata_hides_private_values(
    path: str,
    change: Callable[[dict[str, object]], None],
) -> None:
    """Structural and cross-file violations fail without echoing private data."""
    packet = make_packet()
    document = json.loads(packet[path])
    change(document)
    packet[path] = encode(document)
    with pytest.raises(MetadataError) as failure:
        read_metadata(packet.__getitem__)
    assert PRIVATE not in str(failure.value)


@pytest.mark.parametrize(
    ('path', 'document'),
    [
        (DELIVERY, b'{"task_id":"one","task_id":"two"}'),
        (INPUT, b'schema_version: "1.0"\nfiles: &files []\nmore: *files\n'),
        (INPUT, b'schema_version: "2.0"\nschema_version: "1.0"\nfiles: []\n'),
        (INPUT, b'files: !!bool synthetic-private-canary'),
        (INPUT, b'files: !!timestamp synthetic-private-canary'),
        (INPUT, b'files: !!int ""'),
        (OBSERVATIONS, b'{"observation":{"input":NaN}}'),
        (OBSERVATIONS, b'{"observation":{"input":1e99999}}'),
    ],
)
def test_rejects_noncanonical_serialization(
    path: str,
    document: bytes,
) -> None:
    """Ambiguous documents and non-finite numbers cannot be normalized away."""
    packet = make_packet()
    packet[path] = document
    with pytest.raises(MetadataError, match='invalid serialization'):
        read_metadata(packet.__getitem__)


def test_does_not_read_reference_outside_manifest() -> None:
    """An unmanifested schema never reaches the byte reader."""
    packet = make_packet()
    delivery = json.loads(packet[DELIVERY])
    delivery[_MANIFEST_FIELD].pop(SHAPE)
    packet[DELIVERY] = encode(delivery)
    packet.pop(SHAPE)
    with pytest.raises(MetadataError, match=_MANIFEST_FIELD):
        read_metadata(packet.__getitem__)


def test_scope_not_self_declared_applicability() -> None:
    """Even a type-valid observation claiming applicability must satisfy scope."""
    packet = make_packet()
    row = json.loads(packet[OBSERVATIONS])
    row['observation'].update(input=0, applicable=True)
    packet[OBSERVATIONS] = encode(row)
    with pytest.raises(MetadataError, match=r'outside.*scope'):
        read_metadata(packet.__getitem__)
