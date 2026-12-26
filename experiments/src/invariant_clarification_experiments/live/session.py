"""Research orchestration around the generic application live runtime."""
# flake8: noqa: WPS110, WPS201, WPS202, WPS210, WPS211, WPS214

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from invariant_clarification import (
    ClarificationAnswer,
    ClarificationSession,
    fail,
)
from invariant_clarification.live import (
    ClarificationContext,
    LiveSession,
    LiveSessionError,
    StructuredProvider,
    UsageRecord,
)
from invariant_clarification_experiments.live.task import PreparedTask


@dataclass(frozen=True, slots=True)
class LiveExperimentState:
    """Research view of a live session."""

    context: ClarificationContext
    task: PreparedTask
    session: ClarificationSession
    mode: str
    strategy: str
    provider_model: str
    usage: tuple[UsageRecord, ...]


class LiveExperimentSession:
    """Attach task, mode, and strategy metadata to the application runtime."""

    def __init__(
        self,
        task: PreparedTask,
        runtime: LiveSession,
        *,
        mode: str,
        strategy: str,
    ) -> None:
        """Create a research wrapper around a generic live session."""
        self._task = task
        self._runtime = runtime
        self._mode = mode
        self._strategy = strategy

    @classmethod
    def start(  # noqa: PLR0913
        cls,
        task: PreparedTask,
        provider: StructuredProvider,
        database: Path,
        *,
        mode: str = 'D',
        strategy: str = 'D0',
        session_id: str | None = None,
    ) -> LiveExperimentSession:
        """Start a task-backed session through the application runtime."""
        _validate_mode(mode, strategy)
        context = ClarificationContext(task.task_id, task.agent_context)
        runtime = LiveSession.start(
            context,
            provider,
            database,
            session_id=session_id,
            metadata=_task_metadata(task, mode, strategy),
        )
        return cls(task, runtime, mode=mode, strategy=strategy)

    @classmethod
    def resume(
        cls,
        database: Path,
        session_id: str,
        provider: StructuredProvider | None = None,
    ) -> LiveExperimentSession:
        """Restore task metadata and delegate state restoration to the runtime."""
        metadata = LiveSession.load_metadata(database, session_id)
        task = _task_from_metadata(metadata)
        mode = _text(metadata, 'mode')
        strategy = _text(metadata, 'strategy')
        _validate_mode(mode, strategy)
        context = ClarificationContext(task.task_id, task.agent_context)
        runtime = LiveSession.resume(
            database,
            session_id,
            provider,
            context=context,
        )
        _validate_task_metadata(runtime.metadata_snapshot(), task, mode, strategy)
        return cls(task, runtime, mode=mode, strategy=strategy)

    @property
    def session_id(self) -> str:
        """Return the durable identifier used for resume."""
        return self._runtime.session_id

    @property
    def state(self) -> LiveExperimentState:
        """Return the research state view without duplicating core state."""
        state = self._runtime.state
        return LiveExperimentState(
            context=state.context,
            task=self._task,
            session=state.session,
            mode=self._mode,
            strategy=self._strategy,
            provider_model=state.provider_model,
            usage=state.usage,
        )

    def metadata_snapshot(self) -> dict[str, object]:
        """Return opaque research metadata for inspection by callers."""
        return self._runtime.metadata_snapshot()

    def answer(
        self,
        answer: ClarificationAnswer | str,
        text: str,
        *,
        proposed_candidate: Mapping[str, object] | None = None,
    ) -> LiveExperimentState:
        """Record an answer through the application runtime."""
        self._runtime.answer(answer, text, proposed_candidate=proposed_candidate)
        return self.state

    def propose(self, text: str) -> LiveExperimentState:
        """Record a provider-converted participant proposal."""
        self._runtime.propose(text)
        return self.state


def _task_metadata(task: PreparedTask, mode: str, strategy: str) -> dict[str, object]:
    return {
        'task_id': task.task_id,
        'task_version': task.task_version,
        'bundle_root': task.bundle_root.as_posix(),
        'projection_root': task.projection_root.as_posix(),
        'developer_card': task.developer_card.as_posix(),
        'bundle_digest': task.bundle_digest,
        'projection_digest': task.projection_digest,
        'developer_digest': task.developer_digest,
        'mode': mode,
        'strategy': strategy,
    }


def _task_from_metadata(metadata: Mapping[str, object]) -> PreparedTask:
    return PreparedTask.from_projection(
        task_id=_text(metadata, 'task_id'),
        task_version=_integer(metadata, 'task_version'),
        bundle_root=Path(_text(metadata, 'bundle_root')),
        projection_root=Path(_text(metadata, 'projection_root')),
        developer_card=Path(_text(metadata, 'developer_card')),
        bundle_digest=_text(metadata, 'bundle_digest'),
        projection_digest=_text(metadata, 'projection_digest'),
        developer_digest=_text(metadata, 'developer_digest'),
    )


def _validate_task_metadata(
    metadata: Mapping[str, object],
    task: PreparedTask,
    mode: str,
    strategy: str,
) -> None:
    expected = _task_metadata(task, mode, strategy)
    for key, value in expected.items():
        if metadata.get(key) != value:
            fail(LiveSessionError, f'stored task metadata does not match: {key}')


def _text(source: Mapping[str, object], field: str) -> str:
    value = source.get(field)
    if not isinstance(value, str) or not value:
        fail(LiveSessionError, f'stored live metadata field missing: {field}')
    return value


def _integer(source: Mapping[str, object], field: str) -> int:
    value = source.get(field)
    if not isinstance(value, int) or isinstance(value, bool):
        fail(LiveSessionError, f'stored live metadata field invalid: {field}')
    return value


def _validate_mode(mode: str, strategy: str) -> None:
    if mode != 'D':
        fail(LiveSessionError, 'only mode D is implemented in this slice')
    if strategy not in {'D0', 'D1', 'D2'}:
        fail(LiveSessionError, 'strategy must be D0, D1, or D2')
