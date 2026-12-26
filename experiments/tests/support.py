"""Shared deterministic provider for research integration tests."""
# flake8: noqa: WPS110, WPS204, WPS226

from __future__ import annotations

import json

from invariant_clarification.live import Completion

_FOLLOW_UP_PROMPTS = 2


class Provider:
    """Return deterministic structured completions for research tests."""

    base_url: str = 'http://provider.example/v1'
    model: str = 'test-model'

    def __init__(self) -> None:
        """Create an empty prompt recorder."""
        self.prompts: list[tuple[str, str]] = []

    def complete_json(self, system: str, user: str) -> Completion:
        """Return the next deterministic completion."""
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
