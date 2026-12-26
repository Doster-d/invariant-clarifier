"""Generic live clarification runtime over the deterministic core."""

# flake8: noqa: WPS201, WPS202
from __future__ import annotations

import hashlib
import json
import math
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn, Protocol, cast

from invariant_clarification.domain.candidates import OracleCandidate, Property
from invariant_clarification.domain.enums import ClarificationAnswer
from invariant_clarification.domain.errors import fail
from invariant_clarification.domain.observation import Observation
from invariant_clarification.live.provider import Completion, OmpProvider, ProviderError
from invariant_clarification.persistence.sqlite import SessionStore
from invariant_clarification.session import ClarificationSession, new_session_id

_MAX_PARTICIPANT_TEXT = 20_000
_MIN_CANDIDATES = 2


class LiveSessionError(RuntimeError):
    """The live clarification session cannot continue safely."""


class _ContextEchoError(LiveSessionError):
    """The provider repeated context that must remain outside participant state."""


class StructuredProvider(Protocol):
    """Provide one structured completion without answering for the participant."""

    def complete_json(self, system: str, user: str) -> Completion:
        """Return one provider completion."""
        ...


@dataclass(frozen=True, slots=True)
class ClarificationContext:
    """Task-independent context supplied to a live clarification session."""

    context_id: str
    text: str


@dataclass(frozen=True, slots=True)
class UsageRecord:
    """Non-sensitive usage fields retained for cost accounting."""

    model: str
    request_id: str | None
    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None
    cost: float | None = None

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
            cost=completion.cost,
        )

    def to_dict(self) -> dict[str, object]:
        """Serialize usage metadata for durable session artifacts."""
        return {
            'model': self.model,
            'request_id': self.request_id,
            'prompt_tokens': self.prompt_tokens,
            'completion_tokens': self.completion_tokens,
            'total_tokens': self.total_tokens,
            'cost': self.cost,
        }


@dataclass(frozen=True, slots=True)
class LiveState:
    """Observable state for one generic live clarification session."""

    context: ClarificationContext
    session: ClarificationSession
    provider_model: str
    usage: tuple[UsageRecord, ...]


class LiveSession:
    """Persist one provider-backed clarification session."""

    def __init__(  # noqa: PLR0913
        self,
        context: ClarificationContext,
        session: ClarificationSession,
        database: Path,
        *,
        provider_model: str,
        provider_base_url: str,
        provider_identity: dict[str, object] | None,
        usage: Sequence[UsageRecord],
        metadata: Mapping[str, object] | None,
        provider: StructuredProvider | None,
    ) -> None:
        """Create a live session around a persisted core snapshot."""
        _validate_context(context)
        _secure_database_path(database)
        self._context = context
        self._session = session
        self._database = database.expanduser().resolve()
        self._provider_model = provider_model
        self._provider_base_url = provider_base_url
        self._provider_identity = provider_identity
        self._usage = tuple(usage)
        self._metadata_values = dict(metadata or {})
        self._provider = provider

    @classmethod
    def start(
        cls,
        context: ClarificationContext,
        provider: StructuredProvider,
        database: Path,
        *,
        session_id: str | None = None,
        metadata: Mapping[str, object] | None = None,
    ) -> LiveSession:
        """Call the provider, create a pending question, and persist it."""
        _validate_context(context)
        _secure_database_path(database)
        completions, property_spec, candidates, observations = _provider_seed(
            provider,
            context,
        )
        session = ClarificationSession(
            project_id=context.context_id,
            session_id=session_id or new_session_id(),
            property_spec=property_spec,
            candidates=candidates,
        )
        question = session.select_question(observations)
        if question is None:
            _fail_no_distinguishing_seed()
        provider_model = _configured_provider_model(provider, completions[-1])
        runner = cls(
            context,
            session,
            database,
            provider_model=provider_model,
            provider_base_url=_provider_base_url(provider),
            provider_identity=_provider_identity(provider),
            usage=tuple(
                UsageRecord.from_completion(completion, provider_model)
                for completion in completions
            ),
            metadata=metadata,
            provider=provider,
        )
        runner._persist()
        return runner

    @classmethod
    def load_metadata(cls, database: Path, session_id: str) -> dict[str, object]:
        """Load stored live metadata for a higher-level wrapper."""
        _secure_database_path(database)
        try:
            _session, artifacts = SessionStore(database).load_project(session_id)
        except KeyError:
            fail(LiveSessionError, 'unknown live session')
        return dict(_live_metadata(artifacts))

    @classmethod
    def resume(
        cls,
        database: Path,
        session_id: str,
        provider: StructuredProvider | None = None,
        *,
        context: ClarificationContext | None = None,
    ) -> LiveSession:
        """Restore a live session without creating a fallback session."""
        _secure_database_path(database)
        store = SessionStore(database)
        try:
            session, artifacts = store.load_project(session_id)
        except KeyError:
            fail(LiveSessionError, 'unknown live session')
        live_metadata = _live_metadata(artifacts)
        _validate_stored_context(live_metadata, context)
        if context is None:
            fail(LiveSessionError, 'resumed session context is unavailable')
        provider_model = _text(live_metadata, 'provider_model')
        provider_base_url = _optional_text(live_metadata, 'provider_base_url')
        raw_identity = live_metadata.get('provider_identity')
        provider_identity = raw_identity if isinstance(raw_identity, dict) else None
        _validate_provider(
            provider,
            provider_model,
            provider_base_url,
            provider_identity,
        )
        return cls(
            context,
            session,
            database,
            provider_model=provider_model,
            provider_base_url=provider_base_url,
            provider_identity=provider_identity,
            usage=tuple(_usage(entry) for entry in _sequence(live_metadata, 'usage')),
            metadata=_opaque_metadata(live_metadata),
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
            context=self._context,
            session=self._session,
            provider_model=self._provider_model,
            usage=self._usage,
        )

    def metadata_snapshot(self) -> dict[str, object]:
        """Return a copy of opaque caller metadata for a research wrapper."""
        return dict(self._metadata_values)

    def answer(
        self,
        answer: ClarificationAnswer | str,
        text: str,
        *,
        proposed_candidate: Mapping[str, object] | None = None,
    ) -> LiveState:
        """Record participant text as the decision basis and persist it."""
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
            _proposal_prompt(self._context, self._session, text),
        )
        _reject_context_echo(self._context, completion.content)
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
            _follow_up_prompt(self._context, self._session, text),
        )
        _reject_context_echo(self._context, completion.content)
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
            **self._metadata_values,
            'context_id': self._context.context_id,
            'context_digest': _context_digest(self._context),
            'provider_model': self._provider_model,
            'provider_base_url': self._provider_base_url,
            'provider_identity': self._provider_identity,
            'usage': [record.to_dict() for record in self._usage],
            'metadata': dict(self._metadata_values),
        }


_SYSTEM_PROMPT = (
    'You prepare one clarification seed for Invariant Clarifier. '
    'Do not answer for the participant. Return exactly one JSON object with top-level '
    'keys property, candidates, and observations. The property value must be an object '
    'with property_id, revision, description, scope, and required_data. The '
    'candidates list must contain exactly two or more direct candidate objects. '
    'Each candidate object must have candidate_id "C1" or "C2", interpretation, '
    'property_revision as an integer, scope, required_data as a list, '
    'applicability_expression, sufficiency_expression, predicate_expression, and '
    'status "active". The observations list must contain exactly two or more direct '
    'observation objects, each with input and result. Do not wrap candidates or '
    'observations in another key. Do not omit or rename any required key. Candidates '
    'must contain valid CEL expressions. Use only the supplied clarification context.'
)
_SEED_RETRY_SYSTEM = (
    'Your previous seed did not satisfy the required schema or did not produce a '
    'distinguishing question. Retry once. Return only direct candidate and '
    'observation objects, not wrappers. Every candidate must include a non-empty '
    'candidate_id, interpretation, property_revision, scope, required_data, three '
    'CEL expressions, and status "active". At least one observation must evaluate '
    'to different truth values for two active candidate predicates.'
)
_FOLLOW_UP_SYSTEM = (
    'Continue the same clarification property after a participant decision. '
    'Do not answer for the participant. Return only JSON with observations. '
    'Use the supplied clarification context and active interpretations.'
)


def _follow_up_prompt(
    context: ClarificationContext,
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
        f'Context: {context.context_id}\n'
        f'Participant decision: {text}\n'
        'Generate observations that can distinguish the remaining active '
        f'interpretations:\n{json.dumps(candidates, ensure_ascii=False)}\n\n'
        f'{context.text}'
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
    context: ClarificationContext,
    session: ClarificationSession,
    text: str,
) -> str:
    return (
        f'Context: {context.context_id}\n'
        f'Property: {session.property_spec.to_dict()}\n'
        f'Participant statement: {text}\n'
        'Return a candidate with candidate_id, interpretation, property_revision, '
        'scope, required_data, applicability_expression, sufficiency_expression, '
        'predicate_expression.\n\n'
        f'{context.text}'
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


def _user_prompt(context: ClarificationContext) -> str:
    return (
        f'Context: {context.context_id}\n'
        'Create one disputed property with at least two active interpretations and '
        'at least two JSON observations that produce different P/F outcomes.\n\n'
        f'{context.text}'
    )


def _provider_seed(
    provider: StructuredProvider,
    context: ClarificationContext,
) -> tuple[
    tuple[Completion, ...],
    Property,
    tuple[OracleCandidate, ...],
    tuple[Observation, ...],
]:
    completions: list[Completion] = []
    attempts = 2 if isinstance(provider, OmpProvider) else 1
    for attempt in range(attempts):
        system = (
            _SYSTEM_PROMPT
            if attempt == 0
            else f'{_SYSTEM_PROMPT}\n{_SEED_RETRY_SYSTEM}'
        )
        completion = provider.complete_json(system, _user_prompt(context))
        completions.append(completion)
        try:
            seed = _validated_seed(context, completion.content)
        except _ContextEchoError:
            raise
        except LiveSessionError:
            if attempt + 1 == attempts:
                raise
            continue
        return (tuple(completions), *seed)
    return _fail_no_distinguishing_seed()


def _validated_seed(
    context: ClarificationContext,
    content: str,
) -> tuple[Property, tuple[OracleCandidate, ...], tuple[Observation, ...]]:
    _reject_context_echo(context, content)
    seed = _seed(content)
    if not _seed_distinguishes(context, *seed):
        _fail_no_distinguishing_seed()
    return seed


def _reject_context_echo(context: ClarificationContext, content: str) -> None:
    """Reject provider output that repeats the participant-hidden context."""
    normalized_context = _normalize_context_text(context.text)
    try:
        decoded = json.loads(content)
    except (TypeError, json.JSONDecodeError):
        decoded = content
    if _contains_context_value(decoded, normalized_context):
        fail(_ContextEchoError, 'provider output repeats hidden agent context')


def _contains_context_value(value: object, expected: str) -> bool:
    if isinstance(value, str):
        return _normalize_context_text(value) == expected
    if isinstance(value, Mapping):
        return any(
            _normalize_context_text(key) == expected
            or _contains_context_value(item, expected)
            for key, item in value.items()
        )
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return any(_contains_context_value(item, expected) for item in value)
    return False


def _normalize_context_text(value: str) -> str:
    return ' '.join(value.split())


def _fail_no_distinguishing_seed() -> NoReturn:
    fail(LiveSessionError, 'provider seed has no distinguishing question')


def _seed_distinguishes(
    context: ClarificationContext,
    property_spec: Property,
    candidates: tuple[OracleCandidate, ...],
    observations: tuple[Observation, ...],
) -> bool:
    probe = ClarificationSession(
        project_id=f'{context.context_id}-seed-check',
        session_id='seed-check',
        property_spec=property_spec,
        candidates=candidates,
    )
    return probe.select_question(observations) is not None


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
                    'status': _mapping(entry, 'candidate').get('status', 'active'),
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
        fail(LiveSessionError, 'stored session is not a live clarification session')
    return cast(dict[str, object], artifacts['live'])


def _opaque_metadata(metadata: Mapping[str, object]) -> dict[str, object]:
    raw = metadata.get('metadata')
    if isinstance(raw, dict):
        return dict(raw)
    return dict(metadata)


def _context_digest(context: ClarificationContext) -> str:
    return hashlib.sha256(context.text.encode('utf-8')).hexdigest()


def _validate_stored_context(
    metadata: Mapping[str, object],
    context: ClarificationContext | None,
) -> None:
    if 'context' in metadata:
        fail(LiveSessionError, 'stored live context is not safely resumable')
    stored_id = metadata.get('context_id')
    stored_digest = metadata.get('context_digest')
    if stored_id is None and stored_digest is None:
        return
    if not isinstance(stored_id, str) or not isinstance(stored_digest, str):
        fail(LiveSessionError, 'stored live context reference is invalid')
    if context is not None and (
        context.context_id != stored_id or _context_digest(context) != stored_digest
    ):
        fail(LiveSessionError, 'resumed context does not match')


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


def _usage(source: object) -> UsageRecord:
    values = _mapping(source, 'usage')
    request_id = values.get('request_id')
    return UsageRecord(
        model=_text(values, 'model'),
        request_id=request_id if isinstance(request_id, str) else None,
        prompt_tokens=_optional_int(values.get('prompt_tokens')),
        completion_tokens=_optional_int(values.get('completion_tokens')),
        total_tokens=_optional_int(values.get('total_tokens')),
        cost=_optional_float(values.get('cost')),
    )


def _optional_int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _optional_float(value: object) -> float | None:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    numeric = float(value)
    return numeric if math.isfinite(numeric) else None


def _validate_context(context: ClarificationContext) -> None:
    if not isinstance(context.context_id, str) or not context.context_id.strip():
        fail(LiveSessionError, 'context id is required')
    if not isinstance(context.text, str) or not context.text.strip():
        fail(LiveSessionError, 'context text is required')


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


def _provider_identity(provider: StructuredProvider) -> dict[str, object] | None:
    if isinstance(provider, OmpProvider):
        return {
            'kind': 'omp',
            'executable': provider.executable,
            'model': provider.model,
            'max_time': provider.max_time,
            'max_cost': provider.max_cost,
            'timeout': provider.timeout,
        }
    base_url = getattr(provider, 'base_url', None)
    model = getattr(provider, 'model', None)
    if not isinstance(base_url, str) or not isinstance(model, str):
        return None
    if not base_url.strip() or not model.strip():
        return None
    return {'kind': 'openai-compatible', 'base_url': base_url, 'model': model}


def _provider_base_url(provider: StructuredProvider) -> str:
    identity = _provider_identity(provider)
    base_url = identity.get('base_url') if identity is not None else None
    return base_url if isinstance(base_url, str) else ''


def _configured_provider_model(
    provider: StructuredProvider,
    completion: Completion,
) -> str:
    identity = _provider_identity(provider)
    model = identity.get('model') if identity is not None else None
    return model if isinstance(model, str) and model else completion.model


def _validate_provider(  # noqa: C901
    provider: StructuredProvider | None,
    expected_model: str,
    expected_base_url: str,
    expected_identity: dict[str, object] | None,
) -> None:
    if provider is None:
        return
    if expected_identity is not None:
        if _provider_identity(provider) != expected_identity:
            fail(LiveSessionError, 'resumed provider configuration does not match')
        return
    if isinstance(provider, OmpProvider):
        fail(LiveSessionError, 'resumed OMP identity is unavailable')
    identity = _provider_identity(provider)
    if identity is None:
        if expected_base_url:
            fail(LiveSessionError, 'resumed provider identity is unavailable')
        return
    if (
        identity.get('base_url') != expected_base_url
        or identity.get('model') != expected_model
    ):
        fail(LiveSessionError, 'resumed provider configuration does not match')
