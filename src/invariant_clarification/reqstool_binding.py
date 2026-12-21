"""Bind one effective requirement to the automated SVCs in its Reqstool export."""

from dataclasses import dataclass

from invariant_clarification.domain.errors import fail
from invariant_clarification.integrations.reqstool._binding import (
    ReqstoolBindingError,
    is_qualified_id,
    resolve_export,
)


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

    def qualified_trace(self) -> tuple[str, tuple[str, ...]]:
        """Refuse incomplete or unqualified IDs before generating project checks."""
        svc_ids = self.svc_ids
        if not svc_ids or any(
            not is_qualified_id(entry) for entry in (self.requirement_id, *svc_ids)
        ):
            fail(
                ReqstoolBindingError,
                'qualified native requirement and SVC IDs required',
            )
        return self.requirement_id, svc_ids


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
    if not is_qualified_id(requirement_id):
        fail(ReqstoolBindingError, 'requirement ID must be fully qualified (urn:id)')
    requirement, revisions = resolve_export(export, requirement_id)
    if not revisions:
        fail(ReqstoolBindingError, 'requirement has no effective automated SVC')
    return ReqstoolBinding(
        requirement_id=requirement_id,
        requirement_revision=str(requirement.revision),
        description=requirement.description,
        svc_revisions=revisions,
    )
