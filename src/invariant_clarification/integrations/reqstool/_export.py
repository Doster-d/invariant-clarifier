"""Shape of the Reqstool 1.1 export fields consumed by the binding adapter."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

QUALIFIED_ID_PATTERN = r'^[^:]+:[\s\S]+$'
type Nonempty = Annotated[str, Field(min_length=1)]
type QualifiedId = Annotated[str, Field(pattern=QUALIFIED_ID_PATTERN)]
type RevisionPart = Annotated[int, Field(ge=0)]


class Metadata(BaseModel):
    """Export root and flag for registry filtering."""

    initial_urn: Nonempty
    filtered: bool


class Lifecycle(BaseModel):
    """Native requirement or SVC lifecycle state."""

    state: Literal['effective', 'draft', 'deprecated', 'obsolete']


class Revision(BaseModel):
    """Exact version components reported by Reqstool."""

    model_config = ConfigDict(extra='forbid')

    major: RevisionPart
    minor: RevisionPart
    patch: RevisionPart

    def __str__(self) -> str:
        """Return the external revision without coercing it to a local counter."""
        return f'{self.major}.{self.minor}.{self.patch}'


class ExportRow(BaseModel):
    """Common identity and version fields for exported requirements and SVCs."""

    urn: Nonempty
    local_id: Nonempty = Field(validation_alias='id')
    lifecycle: Lifecycle
    revision: Revision

    @property
    def qualified_id(self) -> str:
        """Derive the identity recorded by the export map key."""
        return f'{self.urn}:{self.local_id}'


class Requirement(ExportRow):
    """Only the selected requirement text and traceability fields are needed."""

    description: Annotated[str, Field(pattern=r'\S')]


class Svc(ExportRow):
    """Native verification method and qualified requirement backlinks."""

    verification: Literal[
        'automated-test', 'manual-test', 'review', 'platform', 'other'
    ]
    requirement_ids: list[QualifiedId]


class Export(BaseModel):
    """Validate the SVC inventory eagerly and only the selected requirement row."""

    metadata: Metadata
    requirements: dict[str, object]
    svcs: dict[QualifiedId, Svc]
