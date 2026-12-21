# flake8: noqa: WPS202
"""Host-owned pytest types and first-around call and fixture wrappers."""

from collections.abc import Callable, Generator, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from sys import modules
from typing import Protocol, cast

from invariant_clarification.atdd_preparation.evidence import ExpectedCheck, Phase
from invariant_clarification.atdd_preparation.oracle import (
    OracleMismatch,
    OracleSignal,
    oracle_pass_scope,
)
from invariant_clarification.domain.enums import Verdict


class PytestReport(Protocol):
    """Attributes read from the host's collection and runtime reports."""

    nodeid: str
    outcome: str


class PytestTestReport(PytestReport, Protocol):
    """Attributes read from the host's runtime reports."""

    when: Phase


class PytestItem(Protocol):
    """Minimal collected node interface supplied by pytest."""

    nodeid: str
    path: Path

    def get_closest_marker(self, name: str) -> object | None:
        """Look up an inherited or local mark by name."""
        ...


class PytestPluginManager(Protocol):
    """Host plugin registration interface."""

    def register(self, _plugin: object, /) -> object:
        """Make marked wrappers visible to the active host before test execution."""
        ...


class PytestConfig(Protocol):
    """Configuration interface supplied by pytest."""

    pluginmanager: PytestPluginManager

    def getoption(self, name: str) -> object:
        """Read the selected pytest option."""
        ...


class PytestSession(Protocol):
    """Collection state supplied by pytest."""

    items: Iterable[PytestItem]  # noqa: WPS110
    config: PytestConfig


class _ExceptionInfo(Protocol):
    value: BaseException  # noqa: WPS110


class PytestCall(Protocol):
    """Exception information supplied by pytest."""

    when: str
    excinfo: _ExceptionInfo | None


class _PytestHost(Protocol):
    Function: type
    TestReport: type

    def hookimpl(
        self, **_options: bool
    ) -> Callable[[Callable[..., object]], object]: ...


def pytest_host() -> _PytestHost:
    """Access pytest only from its explicitly invoked hook environment."""
    return cast(_PytestHost, modules['pytest'])


def is_native(candidate: object, native_type: type) -> bool:
    """Reject subclasses that can replace the host's lifecycle contract."""
    return type(candidate) is native_type  # noqa: WPS516


@dataclass(eq=False, slots=True)
class ScopedHooks:
    """Capture only oracle results originating in a native test body."""

    checks: Mapping[str, ExpectedCheck]
    passed_oracles: dict[str, OracleSignal] = field(default_factory=dict)
    fixture_failures: set[OracleMismatch] = field(default_factory=set)

    def register(self, manager: PytestPluginManager) -> None:
        """Use the already active host's hook marker, without importing pytest."""
        mark = pytest_host().hookimpl(wrapper=True, tryfirst=True)
        mark(ScopedHooks.pytest_pyfunc_call)
        mark(ScopedHooks.pytest_fixture_setup)
        manager.register(self)

    def pytest_pyfunc_call(
        self,
        pyfuncitem: PytestItem,
    ) -> Generator[None, object, object]:
        """Scope definite pass evidence to the native pytest test call."""
        check = self.checks.get(pyfuncitem.nodeid)
        if check is None or check.mismatch_id is None:
            return (yield)
        passed_ids: set[str] = set()
        with oracle_pass_scope(passed_ids):
            result = yield
        if passed_ids:
            mismatch_id = next(iter(passed_ids)) if len(passed_ids) == 1 else None
            self.passed_oracles[pyfuncitem.nodeid] = (Verdict.P, mismatch_id)
        return result

    def pytest_fixture_setup(self) -> Generator[None, object, object]:
        """Suspend body evidence in fixtures and track exceptions before caching."""
        with oracle_pass_scope(None):
            try:
                return (yield)
            except OracleMismatch as error:
                self.fixture_failures.add(error)
                raise
