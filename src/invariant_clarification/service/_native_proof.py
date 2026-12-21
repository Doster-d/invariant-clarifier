"""Trusted native preparation: distinguish a missing grant from a demo session."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum, auto
from hashlib import sha256

from invariant_clarification import GeneratedVerificationSet
from invariant_clarification.domain.errors import PersistenceConflictError
from invariant_clarification.native_preparation.receipt import NativePreparationReceipt
from invariant_clarification.persistence._native_snapshot import (
    NATIVE,
    read_native_snapshot_binding,
)
from invariant_clarification.persistence.workspace._native_artifacts import (
    NativeArtifactEdit,
    NativeFileDigests,
    native_file_metadata,
)


class Preparation(Enum):
    """A missing mode is a demo. A missing native receipt is never a demo."""

    DEMO = auto()
    AWAITING = auto()


@dataclass(frozen=True, slots=True)
class NativeProof:
    """Bind the trusted receipt and the exact edit digests to one base commit."""

    base_commit: str
    receipt: Mapping[str, object]
    files: Mapping[str, NativeFileDigests]

    @classmethod
    def capture(
        cls,
        receipt: NativePreparationReceipt,
        verification: GeneratedVerificationSet,
        edits: Sequence[NativeArtifactEdit],
    ) -> NativeProof:
        """Retain the external revision and normative paths for exact replay."""
        metadata = native_file_metadata(edits)
        receipt.require_publication(
            verification, {edit.path: edit.after for edit in edits}
        )
        recorded = {
            **receipt.as_record(),
            'normative_paths': list(receipt.scope.normative_paths),
            'requirement_description_sha256': sha256(
                receipt.requirement.description.encode()
            ).hexdigest(),
        }
        return cls(receipt.scope.base_commit, recorded, metadata)

    @classmethod
    def restore(cls, snapshot: Mapping[str, object]) -> NativeProof | Preparation:
        """Treat incomplete native evidence as awaiting a fresh publication."""
        if NATIVE not in snapshot:
            return Preparation.DEMO
        try:
            binding = read_native_snapshot_binding(snapshot)
        except PersistenceConflictError:
            return Preparation.AWAITING
        if binding is None or binding.receipt is None:
            return Preparation.AWAITING
        receipt = binding.receipt
        base = receipt.get('base_commit')
        if (
            not isinstance(base, str)
            or not base
            or not receipt.get('native_approval')
            or not receipt.get('rule_stamp')
        ):
            return Preparation.AWAITING
        return cls(base, receipt, binding.files)
