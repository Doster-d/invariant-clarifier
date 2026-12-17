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


@dataclass(frozen=True, slots=True)
class Evaluation:
    """The result of evaluating one candidate on one observation."""

    candidate_id: str
    verdict: Verdict
    diagnostics: tuple[str, ...] = ()
    applicable: bool | None = None
    sufficient: bool | None = None

    def __post_init__(self) -> None:
        """Normalize diagnostics to an immutable tuple."""
        object.__setattr__(
            self,
            _DIAGNOSTICS_KEY,
            string_tuple(self.diagnostics, _DIAGNOSTICS_KEY, allow_empty=True),
        )

    def to_dict(self) -> JsonObject:
        """Serialize an evaluation."""
        return {
            'candidate_id': self.candidate_id,
            'verdict': self.verdict.value,
            _DIAGNOSTICS_KEY: list(self.diagnostics),
            'applicable': self.applicable,
            'sufficient': self.sufficient,
        }

    @classmethod
    def from_dict(cls, source: Mapping[str, object]) -> Evaluation:
        """Restore an evaluation from serialized data."""
        candidate_id = required_string(source.get('candidate_id'), 'candidate_id')
        verdict_value = source.get('verdict')
        if not isinstance(verdict_value, str):
            fail(TypeError, 'verdict string required')
        diagnostics = string_tuple(
            source.get(_DIAGNOSTICS_KEY, []),
            _DIAGNOSTICS_KEY,
            allow_empty=True,
        )
        applicable = source.get('applicable')
        sufficient = source.get('sufficient')
        if applicable is not None and not isinstance(applicable, bool):
            fail(TypeError, 'applicable boolean required')
        if sufficient is not None and not isinstance(sufficient, bool):
            fail(TypeError, 'sufficient boolean required')
        return cls(
            candidate_id=candidate_id,
            verdict=Verdict(verdict_value),
            diagnostics=diagnostics,
            applicable=applicable,
            sufficient=sufficient,
        )


@dataclass(frozen=True, slots=True)
class CommonOracleResult:
    """The common result fields required for modes A through D."""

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
            'observation_schema',  # noqa: WPS226
            json_object(self.observation_schema, 'observation_schema'),  # noqa: WPS226
        )
        object.__setattr__(
            self,
            'run_metadata',
            json_object(  # noqa: WPS226
                self.run_metadata,
                RUN_METADATA_KEY,  # noqa: WPS226
            ),
        )
        required_string(self.cel_oracle, 'cel_oracle')  # noqa: WPS226
        required_string(self.applicability, 'applicability')  # noqa: WPS226
        required_string(self.data_sufficiency, 'data_sufficiency')  # noqa: WPS226
        required_string(self.pytest_wrapper, 'pytest_wrapper')  # noqa: WPS226

    def to_dict(self) -> JsonObject:
        """Serialize the common result."""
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
        """Restore the common result from serialized data."""
        return cls(
            observation_schema=json_object(
                source.get('observation_schema'),
                'observation_schema',
            ),
            cel_oracle=required_string(source.get('cel_oracle'), 'cel_oracle'),
            applicability=required_string(
                source.get('applicability'),
                'applicability',
            ),
            data_sufficiency=required_string(
                source.get('data_sufficiency'),
                'data_sufficiency',
            ),
            pytest_wrapper=required_string(
                source.get('pytest_wrapper'),
                'pytest_wrapper',
            ),
            run_metadata=json_object(source.get(RUN_METADATA_KEY), RUN_METADATA_KEY),
        )
