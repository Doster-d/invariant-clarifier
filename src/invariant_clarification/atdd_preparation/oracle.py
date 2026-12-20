"""Contract for wrappers executing an approved CEL oracle."""

from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar

from invariant_clarification.atdd_preparation.evidence import require_identifier
from invariant_clarification.domain.enums import Verdict
from invariant_clarification.domain.errors import fail
from invariant_clarification.domain.evaluation import Evaluation

type OracleSignal = tuple[Verdict | None, str | None]

_ACTIVE_PASSES: ContextVar[set[str] | None] = ContextVar('atdd_passes', default=None)


@contextmanager
def oracle_pass_scope(passed_ids: set[str] | None) -> Generator[None]:
    """Set the call's pass collector, or suspend it in a fixture scope."""
    token = _ACTIVE_PASSES.set(passed_ids)
    try:
        yield
    finally:
        _ACTIVE_PASSES.reset(token)


def _definite(evaluation: Evaluation) -> bool:
    return evaluation.applicable is True and evaluation.sufficient is True


class OracleMismatch(RuntimeError):  # noqa: N818
    """Signal a definite CEL violation for one declared mismatch ID."""

    def __init__(self, evaluation: Evaluation, *, mismatch_id: str) -> None:
        """Accept only an applicable and sufficient CEL F evaluation."""
        if evaluation.verdict is not Verdict.F or not _definite(evaluation):
            fail(ValueError, 'oracle mismatch requires a definite CEL F verdict')
        require_identifier(mismatch_id, 'mismatch_id')
        self.mismatch_id = mismatch_id
        super().__init__(f'CEL oracle mismatch: {mismatch_id}')


class OracleNotDefinite(RuntimeError):  # noqa: N818
    """Signal that a wrapper did not obtain a definite CEL outcome."""

    def __init__(self, evaluation: Evaluation) -> None:
        """Preserve the evaluator verdict for preparation diagnostics."""
        self.verdict = evaluation.verdict
        super().__init__(f'CEL oracle returned no definite verdict: {self.verdict}')


def require_oracle_match(evaluation: Evaluation, *, mismatch_id: str) -> None:
    """Require a definite pass or raise the typed wrapper failure.

    Pass the actual CEL evaluator result and the externally declared mismatch ID.
    Approval of the oracle and its association with the ID are caller-owned.
    """
    if evaluation.verdict is Verdict.F and _definite(evaluation):
        raise OracleMismatch(evaluation, mismatch_id=mismatch_id)
    require_identifier(mismatch_id, 'mismatch_id')
    if evaluation.verdict is not Verdict.P or not _definite(evaluation):
        raise OracleNotDefinite(evaluation)
    passed_ids = _ACTIVE_PASSES.get()
    if passed_ids is not None:
        passed_ids.add(mismatch_id)
