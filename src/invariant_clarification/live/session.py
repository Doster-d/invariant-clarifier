"""Task-aware live clarification sessions over the existing deterministic core."""

# flake8: noqa: WPS201, WPS202
from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, cast

from invariant_clarification.domain.candidates import OracleCandidate, Property
from invariant_clarification.domain.enums import ClarificationAnswer
from invariant_clarification.domain.errors import fail
from invariant_clarification.domain.observation import Observation
from invariant_clarification.live.provider import Completion, ProviderError
from invariant_clarification.live.task import LiveSessionError, PreparedTask
from invariant_clarification.persistence.sqlite import SessionStore
from invariant_clarification.session import ClarificationSession, new_session_id

_MAX_PARTICIPANT_TEXT = 20_000
_MIN_CANDIDATES = 2


class StructuredProvider(Protocol):
    """Provide one structured completion without answering for the participant."""

    def complete_json(self, system: str, user: str) -> Completion:
        """Return one provider completion."""
        ...


@dataclass(frozen=True, slots=True)
class UsageRecord:
    """Non-sensitive usage fields retained for cost accounting."""

    model: str
    request_id: str | None
    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None

    @classmethod
    def from_completion(
        cls,
        completion: Completion,
        fallback_model: str,
    ) -> UsageRecord:
        """Create usage metadata from a provider completion."""
        return cls(
            model=completion.model or fallback_model,
            request_id=completion.request_id,
            prompt_tokens=completion.prompt_tokens,
            completion_tokens=completion.completion_tokens,
            total_tokens=completion.total_tokens,
        )

    def to_dict(self) -> dict[str, object]:
        """Serialize usage metadata for durable session artifacts."""
        return {
            'model': self.model,
            'request_id': self.request_id,
            'prompt_tokens': self.prompt_tokens,
            'completion_tokens': self.completion_tokens,
            'total_tokens': self.total_tokens,
        }


@dataclass(frozen=True, slots=True)
class LiveState:
    """Observable state for one task-derived mode-D session."""

    task: PreparedTask
    session: ClarificationSession
    mode: str
    strategy: str
    provider_model: str
    usage: tuple[UsageRecord, ...]


class LiveExperimentSession:
    """Persist one task-derived session without changing core semantics."""

    def __init__(  # noqa: PLR0913
        self,
        task: PreparedTask,
        session: ClarificationSession,
        database: Path,
        *,
        mode: str,
        strategy: str,
        provider_model: str,
        provider_base_url: str,
        usage: Sequence[UsageRecord],
        provider: StructuredProvider | None,
    ) -> None:
        """Create a live session around a persisted core snapshot."""
        _secure_database_path(database)
        self._task = task
        self._session = session
        self._database = database.expanduser().resolve()
        self._mode = mode
        self._strategy = strategy
        self._provider_model = provider_model
        self._provider_base_url = provider_base_url
        self._usage = tuple(usage)
        self._provider = provider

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
        """Call the provider, create a pending question, and persist it."""
        _validate_mode(mode, strategy)
        _secure_database_path(database)
        completion = provider.complete_json(
            _SYSTEM_PROMPT,
            _user_prompt(task),
        )
        property_spec, candidates, observations = _seed(completion.content)
        session = ClarificationSession(
            project_id=f'{task.task_id}-{mode}',
            session_id=session_id or new_session_id(),
            property_spec=property_spec,
            candidates=candidates,
        )
        question = session.select_question(observations)
        if question is None:
            fail(LiveSessionError, 'provider seed has no distinguishing question')
        provider_model = _configured_provider_model(provider, completion)
        provider_base_url = _provider_base_url(provider)
        usage = (UsageRecord.from_completion(completion, provider_model),)
        runner = cls(
            task,
            session,
            database,
            mode=mode,
            strategy=strategy,
            provider_model=provider_model,
            provider_base_url=provider_base_url,
            usage=usage,
            provider=provider,
        )
        runner._persist()
        return runner

    @classmethod
    def resume(
        cls,
        database: Path,
        session_id: str,
        provider: StructuredProvider | None = None,
    ) -> LiveExperimentSession:
        """Restore the task and core snapshot without creating the demo session."""
        _secure_database_path(database)
        store = SessionStore(database)
        try:
            session, artifacts = store.load_project(session_id)
        except KeyError:
            fail(LiveSessionError, 'unknown live session')
        metadata = _live_metadata(artifacts)
        provider_model = _text(metadata, 'provider_model')
        provider_base_url = _optional_text(metadata, 'provider_base_url')
        _validate_provider(provider, provider_model, provider_base_url)
        task = PreparedTask.from_projection(
            task_id=_text(metadata, 'task_id'),
            task_version=_integer(metadata, 'task_version'),
            bundle_root=Path(_text(metadata, 'bundle_root')),
            projection_root=Path(_text(metadata, 'projection_root')),
            developer_card=Path(_text(metadata, 'developer_card')),
            bundle_digest=_text(metadata, 'bundle_digest'),
            projection_digest=_text(metadata, 'projection_digest'),
            developer_digest=_text(metadata, 'developer_digest'),
        )
        usage = tuple(_usage(entry) for entry in _sequence(metadata, 'usage'))
        return cls(
            task,
            session,
            database,
            mode=_text(metadata, 'mode'),
            strategy=_text(metadata, 'strategy'),
            provider_model=provider_model,
            provider_base_url=provider_base_url,
            usage=usage,
            provider=provider,
        )

    @property
    def session_id(self) -> str:
        """Return the durable identifier used for resume."""
        return self._session.session_id

    @property
    def state(self) -> LiveState:
        """Return an immutable view of current live state."""
        return LiveState(
            task=self._task,
            session=self._session,
            mode=self._mode,
            strategy=self._strategy,
            provider_model=self._provider_model,
            usage=self._usage,
        )

    def answer(
        self,
        answer: ClarificationAnswer | str,
        text: str,
        *,
        proposed_candidate: Mapping[str, object] | None = None,
    ) -> LiveState:
        """Record the participant's text as the decision basis and persist it."""
        _validate_participant_text(text, 'participant answer')
        typed_answer = ClarificationAnswer(answer)
        if self._session.current_question is None:
            fail(LiveSessionError, 'no open question')
        candidate = None
        if proposed_candidate is not None:
            payload = dict(proposed_candidate)
            payload.setdefault('status', 'active')
            candidate = OracleCandidate.from_dict(payload)
        working = self._session.draft()
        working.apply_answer(
            self._session.current_question.question_id,
            typed_answer,
            source='participant',
            basis=text,
            proposed_candidate=candidate,
        )
        previous_session = self._session
        previous_usage = self._usage
        self._session = working
        try:
            if (
                typed_answer is not ClarificationAnswer.DEFER
                and self._session.current_question is None
                and len(self._session.active_candidates) >= _MIN_CANDIDATES
            ):
                self._advance_question(text)
        except (LiveSessionError, ProviderError, ValueError):
            self._session = previous_session
            self._usage = previous_usage
            self._persist()
            raise
        self._persist()
        return self.state

    def propose(self, text: str) -> LiveState:
        """Convert participant text to a candidate, then record the proposal."""
        if self._provider is None:
            fail(LiveSessionError, 'provider is required to draft a proposal')
        _validate_participant_text(text, 'participant proposal')
        completion = self._provider.complete_json(
            _PROPOSAL_SYSTEM,
            _proposal_prompt(self._task, self._session, text),
        )
        candidate = _proposal_candidate(completion.content)
        self._usage = (
            *self._usage,
            UsageRecord.from_completion(completion, self._provider_model),
        )
        return self.answer(
            ClarificationAnswer.PROPOSE,
            text,
            proposed_candidate=candidate,
        )

    def _advance_question(self, text: str) -> None:
        if self._provider is None:
            fail(
                LiveSessionError,
                'provider is required to continue after this decision',
            )
        completion = self._provider.complete_json(
            _FOLLOW_UP_SYSTEM,
            _follow_up_prompt(self._task, self._session, text),
        )
        observations = _follow_up_observations(completion.content)
        working = self._session.draft()
        if working.select_question(observations) is None:
            fail(LiveSessionError, 'provider follow-up has no distinguishing question')
        self._session = working
        self._usage = (
            *self._usage,
            UsageRecord.from_completion(completion, self._provider_model),
        )

    def _persist(self) -> None:
        _secure_database_path(self._database)
        old_umask = os.umask(0o077)
        try:
            SessionStore(self._database).save_snapshot(
                self._session,
                {'live': self._metadata()},
            )
        finally:
            os.umask(old_umask)
        self._database.chmod(0o600)

    def _metadata(self) -> dict[str, object]:
        return {
            'task_id': self._task.task_id,
            'task_version': self._task.task_version,
            'bundle_root': self._task.bundle_root.as_posix(),
            'projection_root': self._task.projection_root.as_posix(),
            'developer_card': self._task.developer_card.as_posix(),
            'bundle_digest': self._task.bundle_digest,
            'projection_digest': self._task.projection_digest,
            'developer_digest': self._task.developer_digest,
            'mode': self._mode,
            'strategy': self._strategy,
            'provider_model': self._provider_model,
            'provider_base_url': self._provider_base_url,
            'usage': [record.to_dict() for record in self._usage],
        }


_SYSTEM_PROMPT = (
    'You prepare one clarification seed for Invariant Clarifier. '
    'Do not answer for the participant. Return only JSON with property, candidates, '
    'and observations. Candidates must contain valid CEL expressions. '
    'Use only the supplied task context.'
)
_FOLLOW_UP_SYSTEM = (
    'Continue the same clarification property after a participant decision. '
    'Do not answer for the participant. Return only JSON with observations. '
    'Use the supplied task context and active interpretations.'
)


def _follow_up_prompt(
    task: PreparedTask,
    session: ClarificationSession,
    text: str,
) -> str:
    candidates = [
        {
            'candidate_id': candidate.candidate_id,
            'interpretation': candidate.interpretation,
            'predicate_expression': candidate.predicate_expression,
        }
        for candidate in session.active_candidates
    ]
    return (
        f'Task: {task.task_id}\n'
        f'Participant decision: {text}\n'
        'Generate observations that can distinguish the remaining active '
        f'interpretations:\n{json.dumps(candidates, ensure_ascii=False)}\n\n'
        f'{task.agent_context}'
    )


def _follow_up_observations(content: str) -> tuple[Observation, ...]:
    try:
        raw = json.loads(content)
        if not isinstance(raw, dict):
            fail(TypeError, 'follow-up object required')
        return tuple(
            Observation.from_value(_mapping(entry, 'observation'))
            for entry in _sequence(raw, 'observations')
        )
    except (TypeError, ValueError, json.JSONDecodeError):
        fail(LiveSessionError, 'provider follow-up has invalid observations')


_PROPOSAL_SYSTEM = (
    'Convert the participant statement into one candidate interpretation. '
    'Do not decide whether it is correct. Return only JSON with candidate. '
    'Include valid CEL expressions and preserve the participant meaning.'
)


def _proposal_prompt(
    task: PreparedTask,
    session: ClarificationSession,
    text: str,
) -> str:
    return (
        f'Task: {task.task_id}\n'
        f'Property: {session.property_spec.to_dict()}\n'
        f'Participant statement: {text}\n'
        'Return a candidate with candidate_id, interpretation, property_revision, '
        'scope, required_data, applicability_expression, sufficiency_expression, '
        'predicate_expression.\n\n'
        f'{task.agent_context}'
    )


def _proposal_candidate(content: str) -> dict[str, object]:
    try:
        raw = json.loads(content)
        if not isinstance(raw, dict):
            fail(TypeError, 'proposal object required')
        candidate = _mapping(raw.get('candidate'), 'candidate')
        payload = dict(candidate)
        payload.setdefault('status', 'active')
    except (TypeError, ValueError, json.JSONDecodeError):
        fail(LiveSessionError, 'provider proposal has invalid candidate')
    else:
        return payload


def _user_prompt(task: PreparedTask) -> str:
    return (
        f'Task: {task.task_id}\n'
        'Create one disputed property with at least two active interpretations and '
        'at least two JSON observations that produce different P/F outcomes.\n\n'
        f'{task.agent_context}'
    )


def _seed(
    content: str,
) -> tuple[Property, tuple[OracleCandidate, ...], tuple[Observation, ...]]:
    try:
        raw = json.loads(content)
    except (TypeError, json.JSONDecodeError):
        fail(LiveSessionError, 'provider seed is not valid JSON')
    if not isinstance(raw, dict):
        fail(LiveSessionError, 'provider seed must be a JSON object')
    try:
        property_payload = _mapping(raw.get('property'), 'property')
        candidate_payloads = _sequence(raw, 'candidates')
        observation_payloads = _sequence(raw, 'observations')
        property_spec = Property.from_dict(property_payload)
        candidates = tuple(
            OracleCandidate.from_dict(
                {
                    **_mapping(entry, 'candidate'),
                    'status': _mapping(entry, 'candidate').get(
                        'status',
                        'active',
                    ),
                }
            )
            for entry in candidate_payloads
        )
        observations = tuple(
            Observation.from_value(_mapping(entry, 'observation'))
            for entry in observation_payloads
        )
    except (KeyError, TypeError, ValueError):
        fail(
            LiveSessionError,
            'provider seed has invalid property, candidates, or observations',
        )
    if len(candidates) < _MIN_CANDIDATES or len(observations) < _MIN_CANDIDATES:
        fail(LiveSessionError, 'provider seed needs two candidates and observations')
    return property_spec, candidates, observations


def _mapping(source: object, field: str) -> dict[str, object]:
    if not isinstance(source, dict):
        fail(TypeError, f'{field} object required')
    return cast(dict[str, object], source)


def _sequence(source: Mapping[str, object], field: str) -> tuple[object, ...]:
    value = source.get(field)
    if not isinstance(value, list):
        fail(TypeError, f'{field} list required')
    return tuple(value)


def _live_metadata(artifacts: dict[str, object] | None) -> dict[str, object]:
    if not isinstance(artifacts, dict) or not isinstance(artifacts.get('live'), dict):
        fail(LiveSessionError, 'stored session is not a live experiment session')
    return cast(dict[str, object], artifacts['live'])


def _text(source: Mapping[str, object], field: str) -> str:
    value = source.get(field)
    if not isinstance(value, str) or not value:
        fail(LiveSessionError, f'stored live metadata field missing: {field}')
    return value


def _optional_text(source: Mapping[str, object], field: str) -> str:
    raw_value = source.get(field)
    if raw_value is None:
        return ''
    if not isinstance(raw_value, str):
        fail(LiveSessionError, f'stored live metadata field invalid: {field}')
    return raw_value


def _integer(source: Mapping[str, object], field: str) -> int:
    value = source.get(field)
    if not isinstance(value, int) or isinstance(value, bool):
        fail(LiveSessionError, f'stored live metadata field invalid: {field}')
    return value


def _usage(source: object) -> UsageRecord:
    values = _mapping(source, 'usage')
    request_id = values.get('request_id')
    return UsageRecord(
        model=_text(values, 'model'),
        request_id=request_id if isinstance(request_id, str) else None,
        prompt_tokens=_optional_int(values.get('prompt_tokens')),
        completion_tokens=_optional_int(values.get('completion_tokens')),
        total_tokens=_optional_int(values.get('total_tokens')),
    )


def _optional_int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _validate_participant_text(text: str, label: str) -> None:
    if not isinstance(text, str) or not text.strip():
        fail(LiveSessionError, f'{label} text is required')
    if len(text) > _MAX_PARTICIPANT_TEXT:
        fail(LiveSessionError, f'{label} text is too large')


def _secure_database_path(path: Path) -> None:
    database = path.expanduser()
    _reject_database_symlinks(database)
    _secure_database_parent(database.parent)
    if database.exists():
        _secure_existing_database(database)


def _reject_database_symlinks(database: Path) -> None:
    if database.is_symlink():
        fail(LiveSessionError, 'session database symlink is not allowed')
    if any(ancestor.is_symlink() for ancestor in database.parents):
        fail(LiveSessionError, 'session database path symlink is not allowed')


def _secure_database_parent(parent: Path) -> None:
    try:
        parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        parent_stat = parent.stat()
    except OSError:
        fail(LiveSessionError, 'cannot prepare private session directory')
    if parent_stat.st_uid != os.getuid() or parent_stat.st_mode & 0o077:
        fail(LiveSessionError, 'session directory must be owner-only')


def _secure_existing_database(database: Path) -> None:
    try:
        database_stat = database.stat()
        descriptor = os.open(database, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        fail(LiveSessionError, 'cannot inspect session database')
    else:
        os.close(descriptor)
    if (
        not database.is_file()
        or database_stat.st_uid != os.getuid()
        or database_stat.st_mode & 0o077
    ):
        fail(LiveSessionError, 'session database must be owner-only')


def _provider_identity(provider: StructuredProvider) -> tuple[str, str] | None:
    base_url = getattr(provider, 'base_url', None)
    model = getattr(provider, 'model', None)
    if not isinstance(base_url, str) or not isinstance(model, str):
        return None
    if not base_url.strip() or not model.strip():
        return None
    return base_url, model


def _provider_base_url(provider: StructuredProvider) -> str:
    identity = _provider_identity(provider)
    return identity[0] if identity is not None else ''


def _configured_provider_model(
    provider: StructuredProvider,
    completion: Completion,
) -> str:
    identity = _provider_identity(provider)
    return identity[1] if identity is not None else completion.model


def _validate_provider(
    provider: StructuredProvider | None,
    expected_model: str,
    expected_base_url: str,
) -> None:
    if provider is None:
        return
    identity = _provider_identity(provider)
    if identity is None:
        if expected_base_url:
            fail(LiveSessionError, 'resumed provider identity is unavailable')
        return
    if identity != (expected_base_url, expected_model):
        fail(LiveSessionError, 'resumed provider configuration does not match')


def _validate_mode(mode: str, strategy: str) -> None:
    if mode != 'D':
        fail(LiveSessionError, 'only mode D is implemented in this slice')
    if strategy not in {'D0', 'D1', 'D2'}:
        fail(LiveSessionError, 'strategy must be D0, D1, or D2')
