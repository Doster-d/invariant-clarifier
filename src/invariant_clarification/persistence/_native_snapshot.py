"""Encode and decode the persisted binding between a native proof and its files."""

from collections.abc import Mapping
from dataclasses import dataclass

from invariant_clarification.persistence.workspace._native_artifacts import (
    NativeFileDigests,
    read_native_file_metadata,
)

NATIVE = 'native_preparation'
NATIVE_FILES = 'native_files'
_RECEIPT = 'receipt'


@dataclass(frozen=True, slots=True)
class NativeSnapshotBinding:
    """File digests and an optional receipt, which the service validates separately."""

    receipt: Mapping[str, object] | None
    files: Mapping[str, NativeFileDigests]


def native_snapshot_record(
    receipt: Mapping[str, object], files: Mapping[str, NativeFileDigests]
) -> dict[str, object]:
    """Encode an already captured native binding without changing the saved keys."""
    return {_RECEIPT: receipt, NATIVE_FILES: files}


def read_native_snapshot_binding(snapshot: object) -> NativeSnapshotBinding | None:
    """Return no binding if absent; reject a malformed file map if present."""
    native = snapshot.get(NATIVE) if isinstance(snapshot, dict) else None
    if not isinstance(native, dict) or NATIVE_FILES not in native:
        return None
    receipt = native.get(_RECEIPT)
    return NativeSnapshotBinding(
        receipt if isinstance(receipt, dict) else None,
        read_native_file_metadata(native[NATIVE_FILES]),
    )
