"""Verify task-aware live session creation and human decision persistence."""

# flake8: noqa: WPS110, WPS118, WPS204, WPS210, WPS218, WPS226, WPS431
from __future__ import annotations

import json
import shutil
import stat
from pathlib import Path

import pytest

from invariant_clarification.domain.enums import ClarificationAnswer
from invariant_clarification.live.provider import Completion, ProviderError
from invariant_clarification.live.session import (
    LiveExperimentSession,
    LiveSessionError,
)
from invariant_clarification.live.task import prepare_task

_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE = _ROOT / 'tests' / 'fixtures' / 'experiment_task'
_DB_MODE = 0o600
_DIR_MODE = 0o700
_EXPECTED_DECISIONS = 2
_FOLLOW_UP_PROMPTS = 2
_MIN_QUESTIONS = 3


class _Provider:
    base_url = 'http://provider.example/v1'
    model = 'test-model'

    def __init__(self) -> None:
        self.prompts: list[tuple[str, str]] = []

    def complete_json(self, system: str, user: str) -> Completion:
        self.prompts.append((system, user))
        if system.startswith('Convert the participant'):
            content = json.dumps(
                {
                    'candidate': {
                        'candidate_id': 'provider-proposal',
                        'interpretation': 'Use the participant-provided rule.',
                        'property_revision': 1,
                        'scope': 'one tray calculation',
                        'required_data': ['input', 'result'],
                        'applicability_expression': 'true',
                        'sufficiency_expression': 'true',
                        'predicate_expression': 'input.mode == "flexible"',
                    }
                }
            )
        elif len(self.prompts) == _FOLLOW_UP_PROMPTS:
            content = json.dumps(
                {
                    'observations': [
                        {
                            'input': {
                                'capacity': 4,
                                'requested': 4,
                                'mode': 'flexible',
                            },
                            'result': True,
                        },
                    ],
                }
            )
        elif len(self.prompts) > _FOLLOW_UP_PROMPTS:
            content = json.dumps(
                {
                    'observations': [
                        {
                            'input': {
                                'capacity': 4,
                                'requested': 4,
                                'mode': 'strict',
                                'source': 'participant',
                            },
                            'result': True,
                        },
                    ],
                }
            )
        else:
            content = json.dumps(
                {
                    'property': {
                        'property_id': 'synthetic-fit',
                        'revision': 1,
                        'description': 'A tray accepts the requested load.',
                        'scope': 'one tray calculation',
                        'required_data': ['input', 'result'],
                    },
                    'candidates': [
                        {
                            'candidate_id': 'exact-fit',
                            'interpretation': 'Accept only an exact fit.',
                            'property_revision': 1,
                            'scope': 'one tray calculation',
                            'required_data': ['input', 'result'],
                            'applicability_expression': 'true',
                            'sufficiency_expression': 'true',
                            'predicate_expression': 'result == true',
                        },
                        {
                            'candidate_id': 'capacity-fit',
                            'interpretation': 'Accept any load within capacity.',
                            'property_revision': 1,
                            'scope': 'one tray calculation',
                            'required_data': ['input', 'result'],
                            'applicability_expression': 'true',
                            'sufficiency_expression': 'true',
                            'predicate_expression': 'result == false',
                        },
                        {
                            'candidate_id': 'strict-mode',
                            'interpretation': 'Accept only strict-mode results.',
                            'property_revision': 1,
                            'scope': 'one tray calculation',
                            'required_data': ['input', 'result'],
                            'applicability_expression': 'true',
                            'sufficiency_expression': 'true',
                            'predicate_expression': 'input.mode == "strict"',
                        },
                    ],
                    'observations': [
                        {
                            'input': {
                                'capacity': 4,
                                'requested': 4,
                                'mode': 'strict',
                            },
                            'result': True,
                        },
                        {
                            'input': {
                                'capacity': 4,
                                'requested': 5,
                                'mode': 'strict',
                            },
                            'result': False,
                        },
                    ],
                }
            )
        return Completion(
            content=content,
            model='test-model',
            request_id=f'request-{len(self.prompts)}',
            prompt_tokens=3,
            completion_tokens=4,
            total_tokens=7,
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
