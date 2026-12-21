"""Resolve effective requirement and SVC rows in a native Reqstool export."""

import re

from pydantic import ValidationError

from invariant_clarification.domain.errors import fail
from invariant_clarification.integrations.reqstool._export import (
    QUALIFIED_ID_PATTERN,
    Export,
    QualifiedId,
    Requirement,
    Svc,
)

type _SvcRevisions = tuple[tuple[str, str], ...]


class ReqstoolBindingError(ValueError):
    """The export does not establish an effective automated binding."""


def is_qualified_id(identifier: str) -> bool:
    """Return whether the identifier contains both an owner and a local ID."""
    return re.fullmatch(QUALIFIED_ID_PATTERN, identifier) is not None


def resolve_export(
    export: object, requirement_id: str
) -> tuple[Requirement, _SvcRevisions]:
    """Read an unfiltered export and resolve the selected requirement and SVCs."""
    try:
        dataset = Export.model_validate(export, strict=True)
    except ValidationError as error:
        message = 'malformed Reqstool export'
        raise ReqstoolBindingError(message) from error
    if dataset.metadata.filtered:
        fail(ReqstoolBindingError, 'filtered export cannot establish complete coverage')
    requirement = _resolve_requirement(dataset, requirement_id)
    return requirement, _automated_revisions(dataset.svcs, requirement_id)


def _resolve_requirement(dataset: Export, requirement_id: str) -> Requirement:
    if requirement_id.partition(':')[0] != dataset.metadata.initial_urn:
        fail(ReqstoolBindingError, 'requirement does not belong to the exported system')
    if requirement_id not in dataset.requirements:
        fail(ReqstoolBindingError, 'requirement not found in Reqstool export')
    try:
        entry = Requirement.model_validate(
            dataset.requirements[requirement_id],
            strict=True,
        )
    except ValidationError as error:
        message = 'malformed requirement in Reqstool export'
        raise ReqstoolBindingError(message) from error
    if entry.qualified_id != requirement_id:
        fail(ReqstoolBindingError, 'requirement identity does not match its export key')
    if entry.lifecycle.state != 'effective':
        fail(ReqstoolBindingError, 'requirement is not effective')
    return entry


def _automated_revisions(
    svcs: dict[QualifiedId, Svc],
    requirement_id: str,
) -> _SvcRevisions:
    revisions: list[tuple[str, str]] = []
    for svc_id, svc in svcs.items():
        if svc_id != svc.qualified_id:
            fail(ReqstoolBindingError, 'SVC identity does not match its export key')
        if (
            svc.verification == 'automated-test'
            and svc.lifecycle.state == 'effective'
            and requirement_id in svc.requirement_ids
        ):
            revisions.append((svc_id, str(svc.revision)))
    return tuple(sorted(revisions))
