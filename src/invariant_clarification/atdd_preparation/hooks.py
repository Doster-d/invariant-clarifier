"""First-around call and fixture wrappers for the active pytest host."""

from __future__ import annotations

from collections.abc import Generator, Mapping
from dataclasses import dataclass, field
from sys import modules
from types import ModuleType
from typing import TYPE_CHECKING

from invariant_clarification.atdd_preparation.evidence import ExpectedCheck
from invariant_clarification.atdd_preparation.oracle import (
    OracleMismatch,
    OracleSignal,
    oracle_pass_scope,
)
from invariant_clarification.domain.enums import Verdict

if TYPE_CHECKING:
    import pytest


def pytest_host() -> ModuleType:
    """Use the host's public runtime objects without importing the dev dependency."""
    return modules['pytest']


def is_native(candidate: object, native_type: type) -> bool:
    """Reject subclasses that can replace the host's lifecycle contract."""
    return type(candidate) is native_type  # noqa: WPS516


@dataclass(eq=False, slots=True)
class ScopedHooks:
    """Capture only oracle results originating in a native test body."""

    checks: Mapping[str, ExpectedCheck]
    passed_oracles: dict[str, OracleSignal] = field(default_factory=dict)
    fixture_failures: set[OracleMismatch] = field(default_factory=set)

    def register(self, manager: pytest.PytestPluginManager) -> None:
        """Use the already active host's hook marker, without importing pytest."""
        mark = pytest_host().hookimpl(wrapper=True, tryfirst=True)
        mark(ScopedHooks.pytest_pyfunc_call)
        mark(ScopedHooks.pytest_fixture_setup)
        manager.register(self)

    def pytest_pyfunc_call(
        self,
        pyfuncitem: pytest.Function,
    ) -> Generator[None, object, object]:
        """Scope definite pass evidence to the native pytest test call."""
        check = self.checks.get(pyfuncitem.nodeid)
        if check is None or check.mismatch_id is None:
            return (yield)
        passed_ids: set[str] = set()
        with oracle_pass_scope(passed_ids):
            hook_return = yield
        if passed_ids:
            mismatch_id = next(iter(passed_ids)) if len(passed_ids) == 1 else None
            self.passed_oracles[pyfuncitem.nodeid] = (Verdict.P, mismatch_id)
        return hook_return

    def pytest_fixture_setup(self) -> Generator[None, object, object]:
        """Suspend body evidence in fixtures and track exceptions before caching."""
        with oracle_pass_scope(None):
            try:
                return (yield)
            except OracleMismatch as error:
                self.fixture_failures.add(error)
                raise
