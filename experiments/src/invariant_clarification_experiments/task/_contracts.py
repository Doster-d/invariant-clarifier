"""Versioned document bases and shared metadata field contracts."""

import re
from datetime import date
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field

from invariant_clarification_experiments.task._serialization import fail


def _portable_path(path: str) -> str:
    if {'', '.', '..'}.intersection(path.split('/')):
        fail('expected a canonical bundle-relative path')
    return path


def _as_date(raw: object) -> object:
    if isinstance(raw, str):
        if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', raw):
            fail('expected an ISO calendar date')
        return date.fromisoformat(raw)
    return raw


def _pinned_image(image: str) -> str:
    name = image.rsplit('/', maxsplit=1)[-1]
    _, separator, tag = name.rpartition(':')
    if not separator or not tag or tag.casefold() == 'latest':
        fail('reproduction image must specify a version tag or digest')
    return image


def _network_disabled(raw: object) -> Literal[False]:
    if raw is not False:
        fail('network must be explicitly disabled')
    return raw


Text = Annotated[str, Field(pattern=r'\S')]
PathRef = Annotated[
    str, Field(pattern=r'^[^:\\\x00-\x1f\x7f]+$'), AfterValidator(_portable_path)
]
Digest = Annotated[str, Field(pattern=r'^sha256:[a-f0-9]{64}$')]
Argv = Annotated[list[Text], Field(min_length=1)]
IsoDate = Annotated[date, BeforeValidator(_as_date)]
ImageRef = Annotated[Text, AfterValidator(_pinned_image)]
NetworkDisabled = Annotated[Literal[False], BeforeValidator(_network_disabled)]


class ClosedModel(BaseModel):
    """Accept only declared fields without implicit type coercion."""

    model_config = ConfigDict(extra='forbid', strict=True, hide_input_in_errors=True)


class Versioned(ClosedModel):
    """Require the metadata format version."""

    schema_version: Literal['1.0']


class TaskDocument(Versioned):
    """Associate a document with one task."""

    task_id: Text
