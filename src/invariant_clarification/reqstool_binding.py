"""Bind one effective requirement to the automated SVCs in its Reqstool export."""

import re
from dataclasses import dataclass

from pydantic import ValidationError

from invariant_clarification._reqstool_export import (
    QUALIFIED_PATTERN,
    Export,
    QualifiedId,
    Requirement,
    Svc,
)
from invariant_clarification.domain.errors import fail


class ReqstoolBindingError(ValueError):
    """The export does not establish an effective automated binding."""


@dataclass(frozen=True, slots=True)
class ReqstoolBinding:
    """Resolved requirement and complete effective automated SVC revisions."""

    requirement_id: str
    requirement_revision: str
    description: str
    svc_revisions: tuple[tuple[str, str], ...]

    @property
    def svc_ids(self) -> tuple[str, ...]:
        """Return the required qualified SVC IDs in deterministic order."""
        return tuple(svc_id for svc_id, _ in self.svc_revisions)


def resolve_reqstool_binding(export: object, requirement_id: str) -> ReqstoolBinding:
    """Resolve one root-system requirement in a trusted full native export.

    The producer must run Reqstool semantic validation before exporting the same
    unchanged input; export itself can silently drop duplicate or dangling rows.
    Supply the decoded JSON of ``reqstool export --no-filters local -p ...``
    without ID selectors. Reqstool 1.1 does not report those selectors in its
    metadata, so the trusted producer must supply the complete export.

    Only requirements owned by the initial system URN are resolved; imported
    requirements are not resolved even if present. The native ``effective``
    lifecycle is not proof of human approval, which the caller must verify.

    Raises:
        ReqstoolBindingError: The export or selected requirement is invalid, or
            no effective automated SVC is linked to that requirement.
    """
    if not re.fullmatch(QUALIFIED_PATTERN, requirement_id):
        fail(ReqstoolBindingError, 'requirement ID must be fully qualified (urn:id)')
    try:
        dataset = Export.model_validate(export, strict=True)
    except ValidationError as error:
        message = 'malformed Reqstool export'
        raise ReqstoolBindingError(message) from error
    if dataset.metadata.filtered:
        fail(ReqstoolBindingError, 'filtered export cannot establish complete coverage')
    requirement = _resolve_requirement(dataset, requirement_id)
    revisions = _automated_revisions(dataset.svcs, requirement_id)
    if not revisions:
        fail(ReqstoolBindingError, 'requirement has no effective automated SVC')
    return ReqstoolBinding(
        requirement_id=requirement_id,
        requirement_revision=str(requirement.revision),
        description=requirement.description,
        svc_revisions=revisions,
    )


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
) -> tuple[tuple[str, str], ...]:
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
