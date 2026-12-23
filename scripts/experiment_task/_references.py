"""Evidence, requirement units, and observations with their link checks."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Literal

from pydantic import Field, PositiveInt
from scripts.experiment_task import _contracts, _manifest, _semantic
from scripts.experiment_task._serialization import fail, load_json

from invariant_clarification.domain.errors import InvalidObservationError
from invariant_clarification.domain.observation import Observation

if TYPE_CHECKING:
    from collections.abc import Mapping

    from jsonschema.protocols import Validator

EVIDENCE_DIR = 'source/evidence/'
SOURCES = f'{EVIDENCE_DIR}sources.yaml'
REFERENCE_DIR = 'harbor/tests/reference/'
OBSERVATIONS = 'harbor/tests/observations.jsonl'


class Source(_contracts.ClosedModel):
    """One versioned, locally retained evidence item."""

    source_id: _contracts.Text
    title: _contracts.Text
    version: _contracts.Text
    locator: _contracts.Text
    file_ref: _contracts.PathRef


class Sources(_contracts.Versioned):
    """Directory of authoritative source references."""

    sources: list[Source]


class Premise(_contracts.ClosedModel):
    """A domain premise linked to its evidence."""

    statement: _contracts.Text
    source_ref: _contracts.Text


class RequirementUnit(_contracts.ClosedModel):
    """Evaluator-only semantic links for a single property."""

    ru_id: _contracts.Text
    name: _contracts.Text
    rule_ref: _contracts.PathRef
    scope: _contracts.Text
    scope_ref: _contracts.PathRef
    source_refs: Annotated[list[_contracts.Text], Field(min_length=1)]
    ambiguity: _contracts.Text | None
    premises: list[Premise]
    observable: _contracts.PathRef
    mandatory: bool
    observation_refs: list[_contracts.Text]


class RequirementUnits(_contracts.TaskDocument):
    """Versioned registry independent of the closed core's rule models."""

    registry_version: PositiveInt
    units: Annotated[list[RequirementUnit], Field(min_length=1)]


class ObservationRow(_contracts.ClosedModel):
    """One hidden, applicable observation with a defined golden verdict."""

    observation_id: _contracts.Text
    ru_id: _contracts.Text
    schema_ref: _contracts.PathRef
    observation: dict[str, object]
    gold_verdict: Literal['P', 'F']
    basis_ref: _contracts.PathRef
    category: _contracts.Text | None = None


class ReferenceChecks:
    """Validate all reference links and cache schemas within one bundle."""

    def __init__(
        self,
        manifest: _manifest.Manifest,
        sources: Mapping[str, Source],
    ) -> None:
        self._manifest = manifest
        self._sources = sources
        self._schemas: dict[str, Validator] = {}

    def validate(self, registry: RequirementUnits) -> None:
        """Check reciprocal observations and their declared shape and scope."""
        units = _manifest.unique_index(
            registry.units, lambda unit: unit.ru_id, 'requirement unit'
        )
        if not any(unit.mandatory for unit in units.values()):
            fail('registry requires a mandatory requirement unit')
        links: dict[str, set[str]] = {}
        for unit in units.values():
            links[unit.ru_id] = self._check_unit(unit)
            self._load_schema(unit.scope_ref)
            self._load_schema(unit.observable)
        self._check_links(units, links)

    def _check_unit(self, unit: RequirementUnit) -> set[str]:
        self._manifest.require(unit.rule_ref, under=REFERENCE_DIR)
        if not self._sources.keys() >= set(unit.source_refs):
            fail('unresolved requirement unit source identifier')
        for premise in unit.premises:
            if premise.source_ref not in self._sources:
                fail('unresolved premise source identifier')
        links = set(unit.observation_refs)
        duplicate_links = len(links) != len(unit.observation_refs)
        if duplicate_links or (unit.mandatory and not links):
            fail('invalid requirement unit observation links')
        return links

    def _load_schema(self, path: str) -> None:
        if path not in self._schemas:
            self._manifest.require(path, under=REFERENCE_DIR)
            self._schemas[path] = _semantic.offline_schema(self._manifest.read(path))

    def _check_links(
        self,
        units: Mapping[str, RequirementUnit],
        links: Mapping[str, set[str]],
    ) -> None:
        rows = self._manifest.read(OBSERVATIONS)
        seen: set[str] = set()
        for line in rows.splitlines():
            row = _manifest.typed(ObservationRow, load_json(line))
            if row.observation_id in seen:
                fail('duplicate observation identifier')
            seen.add(row.observation_id)
            references = links.get(row.ru_id)
            if references is None or row.observation_id not in references:
                fail('observation and requirement unit links are not reciprocal')
            references.remove(row.observation_id)
            self._check_observation(row, units[row.ru_id])
        if any(links.values()):
            fail('unresolved requirement unit observation identifier')

    def _check_observation(self, row: ObservationRow, unit: RequirementUnit) -> None:
        if row.schema_ref != unit.observable or row.basis_ref != unit.rule_ref:
            fail('observation schema or basis does not match its requirement unit')
        try:
            Observation.from_dict(row.observation)
        except InvalidObservationError:
            fail('invalid core observation')
        # jsonschema's object and array checks expect plain dicts and lists.
        if not _semantic.matches(self._schemas[unit.observable], row.observation):
            fail('observation does not match its observable schema')
        if not _semantic.matches(self._schemas[unit.scope_ref], row.observation):
            fail('observation is outside its requirement unit scope')
