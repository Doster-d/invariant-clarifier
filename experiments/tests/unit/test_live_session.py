"""Verify task-aware live session creation and human decision persistence."""

# flake8: noqa: WPS110, WPS118, WPS204, WPS210, WPS218, WPS226, WPS431
from __future__ import annotations

import json
import shutil
import sqlite3
import stat
import sys
from pathlib import Path

import pytest

from invariant_clarification import ClarificationAnswer
from invariant_clarification.live import (
    ClarificationContext,
    Completion,
    LiveSession,
    OmpProvider,
    ProviderError,
)
from invariant_clarification_experiments.live import (
    LiveExperimentSession,
    LiveSessionError,
    prepare_task,
)

from ..support import Provider as _Provider

_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE = _ROOT / 'tests' / 'fixtures' / 'experiment_task'
_LEGACY_FIXTURE = _ROOT / 'tests' / 'fixtures' / 'legacy_live_session.sqlite3'
_DB_MODE = 0o600
_DIR_MODE = 0o700
_EXPECTED_DECISIONS = 2
_FOLLOW_UP_PROMPTS = 2
_MIN_QUESTIONS = 3


class _EchoProvider:
    """Return a provider payload that repeats the hidden context."""

    base_url = 'http://provider.example/v1'
    model = 'echo-model'

    def __init__(self, context_text: str) -> None:
        """Store the context that the provider will echo."""
        self._context_text = context_text

    def complete_json(self, system: str, user: str) -> Completion:
        """Repeat the context to test the output boundary."""
        return Completion(
            content=json.dumps({'echo': self._context_text}),
            model=self.model,
            request_id='echo-request',
            prompt_tokens=1,
            completion_tokens=1,
            total_tokens=2,
        )


class _KeyEchoProvider(_EchoProvider):
    """Return a provider payload with the hidden context as an object key."""

    def complete_json(self, system: str, user: str) -> Completion:
        """Repeat the context as a JSON object key."""
        return Completion(
            content=json.dumps({self._context_text: 1}),
            model=self.model,
            request_id='key-echo-request',
            prompt_tokens=1,
            completion_tokens=1,
            total_tokens=2,
        )


def test_prepare_task_projects_only_agent_context_and_card_separately(
    tmp_path: Path,
) -> None:
    """Project the agent context separately from the developer card."""
    task = prepare_task(_FIXTURE, tmp_path / 'projections')

    assert task.task_id == 'synthetic-001'
    assert task.developer_card.exists()
    assert 'developer-card.md' not in task.agent_context
    assert 'canary.txt' not in task.agent_context
    assert 'Synthetic input context.' in task.agent_context


def test_prepare_task_works_outside_repository_cwd(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Use the packaged validator when the caller changes directory."""
    monkeypatch.chdir(tmp_path)
    task = prepare_task(_FIXTURE, tmp_path / 'projections')

    assert task.task_id == 'synthetic-001'


def test_live_session_requires_a_distinguishing_provider_seed(
    tmp_path: Path,
) -> None:
    """Start a live session from a distinguishing provider seed."""
    task = prepare_task(_FIXTURE, tmp_path / 'projections')
    provider = _Provider()

    session = LiveExperimentSession.start(
        task,
        provider,
        tmp_path / 'session.sqlite3',
        mode='D',
        strategy='D0',
    )

    assert session.state.task.task_id == 'synthetic-001'
    assert session.state.session.current_question is not None
    assert provider.prompts
    assert 'developer-card.md' not in provider.prompts[0][1]
    assert 'canary.txt' not in provider.prompts[0][1]


def test_live_session_rejects_context_echo_before_persisting(
    tmp_path: Path,
) -> None:
    """Reject provider output that repeats agent-only context."""
    task = prepare_task(_FIXTURE, tmp_path / 'projections')
    database = tmp_path / 'session.sqlite3'

    with pytest.raises(LiveSessionError, match='hidden agent context'):
        LiveExperimentSession.start(
            task,
            _EchoProvider(task.agent_context),
            database,
            mode='D',
        )
    assert not database.exists()


def test_live_session_rejects_context_key_before_persisting(
    tmp_path: Path,
) -> None:
    """Reject provider output that repeats context as an object key."""
    task = prepare_task(_FIXTURE, tmp_path / 'projections')
    database = tmp_path / 'session.sqlite3'

    with pytest.raises(LiveSessionError, match='hidden agent context'):
        LiveExperimentSession.start(
            task,
            _KeyEchoProvider(task.agent_context),
            database,
            mode='D',
        )

    assert not database.exists()


def test_omp_context_echo_does_not_retry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Stop after an OMP context echo instead of retrying it."""
    task = prepare_task(_FIXTURE, tmp_path / 'projections')
    database = tmp_path / 'session.sqlite3'
    calls: list[tuple[str, str]] = []
    echoed = Completion(
        content=json.dumps({'echo': task.agent_context}),
        model='omp-test',
        request_id='echo-request',
        prompt_tokens=1,
        completion_tokens=1,
        total_tokens=2,
    )
    valid = _Provider().complete_json('', '')
    responses = [echoed, valid]

    def complete_json(provider: OmpProvider, system: str, user: str) -> Completion:
        calls.append((system, user))
        return responses.pop(0)

    monkeypatch.setattr(OmpProvider, 'complete_json', complete_json)

    with pytest.raises(LiveSessionError, match='hidden agent context'):
        LiveExperimentSession.start(
            task,
            OmpProvider(executable=sys.executable, model='omp-test'),
            database,
            mode='D',
        )

    assert len(calls) == 1
    assert not database.exists()


def test_context_echo_detector_decodes_unicode_escapes(tmp_path: Path) -> None:
    """Reject a context echo encoded with JSON Unicode escapes."""
    context = ClarificationContext('unicode-context', 'Скрытый контекст')
    database = tmp_path / 'session.sqlite3'

    with pytest.raises(LiveSessionError, match='hidden agent context'):
        LiveSession.start(context, _EchoProvider(context.text), database)

    assert not database.exists()


def test_live_session_stores_only_context_reference(
    tmp_path: Path,
) -> None:
    """Keep agent context out of durable live metadata."""
    task = prepare_task(_FIXTURE, tmp_path / 'projections')
    database = tmp_path / 'session.sqlite3'
    runner = LiveExperimentSession.start(task, _Provider(), database, mode='D')

    stored = LiveSession.load_metadata(database, runner.session_id)

    assert stored['context_id'] == task.task_id
    assert isinstance(stored['context_digest'], str)
    assert 'Synthetic input context.' not in json.dumps(stored)

    with sqlite3.connect(database) as connection:
        snapshots = connection.execute(
            'SELECT snapshot FROM session_revisions WHERE session_id = ? '
            'UNION ALL '
            'SELECT snapshot FROM project_artifact_revisions WHERE session_id = ?',
            (runner.session_id, runner.session_id),
        ).fetchall()
    assert snapshots
    assert all('Synthetic input context.' not in row[0] for row in snapshots)


def test_human_text_decisions_persist_and_resume_without_demo_fallback(
    tmp_path: Path,
) -> None:
    """Persist participant decisions and resume without demo fallback."""
    task = prepare_task(_FIXTURE, tmp_path / 'projections')
    database = tmp_path / 'session.sqlite3'
    provider = _Provider()
    runner = LiveExperimentSession.start(task, provider, database, mode='D')
    assert stat.S_IMODE(database.stat().st_mode) == _DB_MODE
    assert stat.S_IMODE(database.parent.stat().st_mode) == _DIR_MODE
    first_question = runner.state.session.current_question
    assert first_question is not None
    first_question_id = first_question.question_id

    proposed = runner.answer(
        ClarificationAnswer.PROPOSE,
        'Use the participant-provided strict interpretation.',
        proposed_candidate={
            'candidate_id': 'participant-proposal',
            'interpretation': 'Use the participant-provided strict interpretation.',
            'property_revision': 1,
            'scope': 'one tray calculation',
            'required_data': ['input', 'result'],
            'applicability_expression': 'true',
            'sufficiency_expression': 'true',
            'predicate_expression': 'input.mode == "flexible"',
        },
    )
    assert proposed.session.decisions[-1].basis == (
        'Use the participant-provided strict interpretation.'
    )
    assert len(provider.prompts) == _FOLLOW_UP_PROMPTS
    assert proposed.session.current_question is not None
    assert proposed.session.current_question.question_id != first_question_id

    continuation_provider = _Provider()
    resumed = LiveExperimentSession.resume(
        database, runner.session_id, continuation_provider
    )
    second_question = resumed.state.session.current_question
    assert second_question is not None
    second_question_id = second_question.question_id
    advanced = resumed.answer(
        ClarificationAnswer.ACCEPT,
        'The follow-up observation separates the remaining interpretations.',
    )

    assert len(advanced.session.decisions) == _EXPECTED_DECISIONS
    assert len(advanced.session.questions) >= _MIN_QUESTIONS
    assert advanced.session.current_question is not None
    assert advanced.session.questions[1].question_id == second_question_id
    assert len(provider.prompts) == _FOLLOW_UP_PROMPTS
    assert len(continuation_provider.prompts) == 1
    assert advanced.session.project_id != 'kt-02-control-scenario'
    assert (
        LiveExperimentSession.resume(database, runner.session_id).state.session.revision
        == advanced.session.revision
    )


def test_resume_legacy_snapshot_preserves_research_metadata(tmp_path: Path) -> None:
    """Restore a database emitted by the pre-split live runtime."""
    task = prepare_task(_FIXTURE, tmp_path / 'projections')
    database = tmp_path / 'legacy.sqlite3'
    shutil.copy2(_LEGACY_FIXTURE, database)
    database.chmod(_DB_MODE)

    with sqlite3.connect(database) as connection:
        session_row = connection.execute(
            'SELECT session_id FROM session_revisions ORDER BY revision DESC LIMIT 1'
        ).fetchone()
        assert session_row is not None
        session_id = session_row[0]
        artifact_row = connection.execute(
            'SELECT revision, snapshot FROM project_artifact_revisions '
            'WHERE session_id = ? ORDER BY revision DESC LIMIT 1',
            (session_id,),
        ).fetchone()
        assert artifact_row is not None
        artifact_revision, raw_snapshot = artifact_row
        artifacts = json.loads(raw_snapshot)
        live = artifacts['live']
        live['bundle_root'] = task.bundle_root.as_posix()
        live['projection_root'] = task.projection_root.as_posix()
        live['developer_card'] = task.developer_card.as_posix()
        connection.execute(
            'UPDATE project_artifact_revisions SET snapshot = ? '
            'WHERE session_id = ? AND revision = ?',
            (
                json.dumps(artifacts, sort_keys=True),
                session_id,
                artifact_revision,
            ),
        )
        connection.commit()

    resumed = LiveExperimentSession.resume(database, session_id, _Provider())

    assert resumed.state.task.task_id == task.task_id
    assert resumed.state.task.bundle_digest == task.bundle_digest
    assert resumed.state.task.projection_digest == task.projection_digest
    assert resumed.state.mode == 'D'
    assert resumed.state.strategy == 'D2'
    assert resumed.state.provider_model == 'test-model'
    assert resumed.state.usage
    assert resumed.state.session.session_id == session_id

    after_answer = resumed.answer(
        ClarificationAnswer.DEFER,
        'Keep the legacy session open for the participant.',
    )
    restored = LiveExperimentSession.resume(database, session_id)

    assert restored.state.session.session_id == after_answer.session.session_id
    assert restored.state.session.revision == after_answer.session.revision
    assert restored.state.session.decisions[-1].basis == (
        'Keep the legacy session open for the participant.'
    )
    assert restored.state.task.task_id == task.task_id
    assert restored.state.strategy == 'D2'
    assert restored.state.usage == after_answer.usage


def test_resume_rejects_changed_provider_configuration(tmp_path: Path) -> None:
    """Reject resume when the provider endpoint changes."""
    task = prepare_task(_FIXTURE, tmp_path / 'projections')
    database = tmp_path / 'session.sqlite3'
    runner = LiveExperimentSession.start(task, _Provider(), database, mode='D')
    changed = _Provider()
    changed.base_url = 'http://other-provider.example/v1'

    with pytest.raises(LiveSessionError, match='provider configuration'):
        LiveExperimentSession.resume(database, runner.session_id, changed)


def test_resume_rejects_tampered_agent_projection(tmp_path: Path) -> None:
    """Reject resume when the provider prompt projection changes."""
    task = prepare_task(_FIXTURE, tmp_path / 'projections')
    database = tmp_path / 'session.sqlite3'
    runner = LiveExperimentSession.start(task, _Provider(), database, mode='D')
    instruction = task.projection_root / 'instruction.md'
    instruction.write_text(instruction.read_text('utf-8') + '\ntampered', 'utf-8')

    with pytest.raises(LiveSessionError, match='projection changed'):
        LiveExperimentSession.resume(database, runner.session_id)


def test_resume_rejects_tampered_developer_card(tmp_path: Path) -> None:
    """Reject resume when the developer card changes."""
    task = prepare_task(_FIXTURE, tmp_path / 'projections')
    database = tmp_path / 'session.sqlite3'
    runner = LiveExperimentSession.start(task, _Provider(), database, mode='D')
    task.developer_card.write_text(
        task.developer_card.read_text('utf-8') + '\ntampered',
        'utf-8',
    )

    with pytest.raises(LiveSessionError, match='developer card changed'):
        LiveExperimentSession.resume(database, runner.session_id)


def test_resume_rejects_tampered_bundle_file(tmp_path: Path) -> None:
    """Reject resume when a non-agent bundle file changes."""
    bundle = tmp_path / 'bundle'
    shutil.copytree(_FIXTURE, bundle)
    task = prepare_task(bundle, tmp_path / 'projections')
    database = tmp_path / 'session.sqlite3'
    runner = LiveExperimentSession.start(task, _Provider(), database, mode='D')
    source = bundle / 'source' / 'swt-bench.json'
    source.write_text(source.read_text('utf-8') + '\ntampered', 'utf-8')

    with pytest.raises(LiveSessionError, match='experiment bundle changed'):
        LiveExperimentSession.resume(database, runner.session_id)


def test_prepare_task_rejects_symlinked_projection_root(tmp_path: Path) -> None:
    """Reject an operator projection path that follows a symlink."""
    target = tmp_path / 'target'
    target.mkdir()
    projection = tmp_path / 'projection'
    projection.symlink_to(target, target_is_directory=True)

    with pytest.raises(LiveSessionError, match='projection destination symlink'):
        prepare_task(_FIXTURE, projection)


def test_follow_up_failure_preserves_resumable_question(tmp_path: Path) -> None:
    """Keep the prior question when a follow-up provider call fails."""

    class FailingProvider(_Provider):
        def complete_json(self, system: str, user: str) -> Completion:
            if len(self.prompts) == 1:
                raise ProviderError('follow-up failed')  # noqa: TRY003
            return super().complete_json(system, user)

    task = prepare_task(_FIXTURE, tmp_path / 'projections')
    database = tmp_path / 'session.sqlite3'
    provider = FailingProvider()
    runner = LiveExperimentSession.start(task, provider, database, mode='D')
    current_question = runner.state.session.current_question
    assert current_question is not None
    question_id = current_question.question_id

    with pytest.raises(ProviderError, match='follow-up failed'):
        runner.answer(ClarificationAnswer.ACCEPT, 'Accept this interpretation.')

    resumed = LiveExperimentSession.resume(database, runner.session_id)
    resumed_question = resumed.state.session.current_question
    assert resumed_question is not None
    assert resumed_question.question_id == question_id
    assert not resumed.state.session.decisions


def test_malformed_bundle_manifest_is_rejected(tmp_path: Path) -> None:
    """Reject a bundle manifest with the wrong JSON shape."""
    bundle = tmp_path / 'bundle'
    bundle.mkdir()
    (bundle / 'delivery_contract.json').write_text('[]', 'utf-8')

    with pytest.raises(LiveSessionError, match='manifest must be an object'):
        prepare_task(bundle, tmp_path / 'projections')


def test_invalid_provider_seed_does_not_persist_a_session(tmp_path: Path) -> None:
    """Avoid persisting state when the provider seed is invalid."""

    class InvalidProvider(_Provider):
        def complete_json(self, system: str, user: str) -> Completion:
            completion = super().complete_json(system, user)
            return Completion(
                content='{"property": {}}',
                model=completion.model,
                request_id=completion.request_id,
                prompt_tokens=completion.prompt_tokens,
                completion_tokens=completion.completion_tokens,
                total_tokens=completion.total_tokens,
            )

    task = prepare_task(_FIXTURE, tmp_path / 'projections')
    database = tmp_path / 'session.sqlite3'

    with pytest.raises(LiveSessionError, match='provider seed'):
        LiveExperimentSession.start(task, InvalidProvider(), database, mode='D')

    assert not database.exists()


def test_generic_live_session_starts_without_a_task_bundle(tmp_path: Path) -> None:
    """Start the application runtime from a synthetic clarification context."""
    provider = _Provider()
    context = ClarificationContext('synthetic-context', 'Synthetic input context.')

    runner = LiveSession.start(context, provider, tmp_path / 'session.sqlite3')

    assert runner.state.context == context
    assert runner.state.session.current_question is not None
    assert (tmp_path / 'session.sqlite3').exists()
