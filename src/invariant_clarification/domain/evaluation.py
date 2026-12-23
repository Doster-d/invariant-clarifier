"""Evaluation and common-result models."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import cast

from invariant_clarification.domain.enums import Verdict
from invariant_clarification.domain.errors import fail
from invariant_clarification.domain.frozen import mutable_json
from invariant_clarification.domain.types import JsonObject
from invariant_clarification.domain.validation import (
    json_object,
    required_string,
    string_tuple,
)

RUN_METADATA_KEY = 'run_metadata'
_DIAGNOSTICS_KEY = 'diagnostics'


def _consistent_stages(
    verdict: Verdict,
    *,
    applicable: bool | None,
    sufficient: bool | None,
) -> bool:
    """Match known completed-stage results; missing legacy flags are unknown."""
    if verdict is Verdict.NA:
        return applicable is not True and sufficient is None
    if applicable is False:
        return False
    if verdict is Verdict.U:
        return sufficient is not True
    # P/F complete both stages; ERROR can occur before either one completes.
    # Any known completed stage must be true for those three verdicts.
    return sufficient is not False


@dataclass(frozen=True, slots=True)
class Evaluation:
    """Record one candidate evaluation for one observation.

    Args:
        candidate_id: Identifier of the evaluated candidate.
        verdict: Evaluation outcome, such as ``P``, ``F``, ``U``, ``NA``,
            or ``ERROR``.
        diagnostics: Error or diagnostic messages associated with the result.
        applicable: Applicability result when it was evaluated.
        sufficient: Data-sufficiency result when it was evaluated.
    """

    candidate_id: str
    verdict: Verdict
    diagnostics: tuple[str, ...] = ()
    applicable: bool | None = None
    sufficient: bool | None = None

    def __post_init__(self) -> None:
        """Validate the verdict and stage flags, and freeze diagnostics."""
        if not isinstance(self.verdict, Verdict):
            fail(TypeError, 'verdict enum required')
        if self.applicable is not None and not isinstance(self.applicable, bool):
            fail(TypeError, 'applicable boolean required')
        if self.sufficient is not None and not isinstance(self.sufficient, bool):
            fail(TypeError, 'sufficient boolean required')
        if not _consistent_stages(
            self.verdict, applicable=self.applicable, sufficient=self.sufficient
        ):
            fail(ValueError, 'verdict conflicts with applicability or sufficiency')
        object.__setattr__(
            self,
            _DIAGNOSTICS_KEY,
            string_tuple(self.diagnostics, _DIAGNOSTICS_KEY, allow_empty=True),
        )

    def to_dict(self) -> JsonObject:
        """Return the evaluation as a JSON-compatible dictionary."""
        return {
            'candidate_id': self.candidate_id,
            'verdict': self.verdict.value,
            _DIAGNOSTICS_KEY: list(self.diagnostics),
            'applicable': self.applicable,
            'sufficient': self.sufficient,
        }

    @classmethod
    def from_dict(cls, source: Mapping[str, object]) -> Evaluation:
        """Restore an evaluation; omitted diagnostics are empty and flags unknown.

        Raises:
            TypeError: For invalid verdict, diagnostics container, or flag types.
            ValueError: If the candidate ID, verdict, stage outcomes, or diagnostics
                are invalid.
        """
        candidate_id = required_string(source.get('candidate_id'), 'candidate_id')
        verdict_value = source.get('verdict')
        if not isinstance(verdict_value, str):
            fail(TypeError, 'verdict string required')
        return cls(
            candidate_id=candidate_id,
            verdict=Verdict(verdict_value),
            diagnostics=cast(tuple[str, ...], source.get(_DIAGNOSTICS_KEY, ())),
            applicable=cast(bool | None, source.get('applicable')),
            sufficient=cast(bool | None, source.get('sufficient')),
        )


@dataclass(frozen=True, slots=True)
class CommonOracleResult:
    """Store fields shared by generated oracle results.

    Args:
        observation_schema: JSON object describing observation data.
        cel_oracle: CEL expression or generated oracle text.
        applicability: Applicability rule description.
        data_sufficiency: Data-sufficiency rule description.
        pytest_wrapper: Name or source of the pytest wrapper.
        run_metadata: JSON object containing run metadata.
    """

    observation_schema: JsonObject
    cel_oracle: str
    applicability: str
    data_sufficiency: str
    pytest_wrapper: str
    run_metadata: JsonObject

    def __post_init__(self) -> None:
        """Validate the common result fields."""
        object.__setattr__(
            self,
            'observation_schema',
            json_object(self.observation_schema),
        )
        object.__setattr__(
            self,
            'run_metadata',
            json_object(self.run_metadata),
        )
        required_string(self.cel_oracle, 'cel_oracle')
        required_string(self.applicability, 'applicability')
        required_string(self.data_sufficiency, 'data_sufficiency')
        required_string(self.pytest_wrapper, 'pytest_wrapper')

    def to_dict(self) -> JsonObject:
        """Return the common result as a JSON-compatible dictionary."""
        return cast(
            JsonObject,
            {
                'observation_schema': mutable_json(self.observation_schema),
                'cel_oracle': self.cel_oracle,
                'applicability': self.applicability,
                'data_sufficiency': self.data_sufficiency,
                'pytest_wrapper': self.pytest_wrapper,
                RUN_METADATA_KEY: mutable_json(self.run_metadata),
            },
        )

    @classmethod
    def from_dict(
        cls,
        source: Mapping[str, object],
    ) -> CommonOracleResult:
        """Restore a result with its required text and two JSON objects.

        Raises:
            InvalidObservationError: If either object field contains non-JSON data.
            TypeError: If either object field is JSON-compatible but not an object.
            ValueError: If required text is missing, empty, or not a string.
        """
        return cls(
            observation_schema=cast(JsonObject, source.get('observation_schema')),
            cel_oracle=cast(str, source.get('cel_oracle')),
            applicability=cast(str, source.get('applicability')),
            data_sufficiency=cast(str, source.get('data_sufficiency')),
            pytest_wrapper=cast(str, source.get('pytest_wrapper')),
            run_metadata=cast(JsonObject, source.get(RUN_METADATA_KEY)),
        )
