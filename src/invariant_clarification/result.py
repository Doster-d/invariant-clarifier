"""Validate the common result format shared by experiment modes."""

from collections.abc import Mapping

from reqstool_python_decorators.decorators.decorators import Requirements

from invariant_clarification.domain.errors import fail
from invariant_clarification.domain.evaluation import CommonOracleResult


@Requirements('invariant-clarification:CORE_0006')
def validate_common_oracle_result(
    source: Mapping[str, object],
) -> CommonOracleResult:
    """Validate and return one common oracle result."""
    if not isinstance(source, Mapping):
        fail(TypeError, 'mapping required')
    return CommonOracleResult.from_dict(source)
