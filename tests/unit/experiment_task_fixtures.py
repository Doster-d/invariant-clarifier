"""Independent synthetic documents for experiment metadata tests."""

import json

DELIVERY = 'delivery_contract.json'
INPUT = 'input.yaml'
PREPARATION = 'preparation.yaml'
SOURCE = 'source/swt-bench.json'
RU = 'harbor/tests/requirement_units.yaml'
REFERENCE = 'harbor/tests/reference/'
SHAPE = f'{REFERENCE}shape.json'
SCOPE = f'{REFERENCE}scope.json'
RULE = f'{REFERENCE}rule.md'
REPRODUCTION = 'harbor/tests/reproduction.yaml'
OBSERVATIONS = 'harbor/tests/observations.jsonl'
DIALECT = 'https://json-schema.org/draft/2020-12/schema'
PRIVATE = 'synthetic-private-canary'
DIGEST_LENGTH = 64
_MATCHING_HEX = 'd' * DIGEST_LENGTH
_DIFFERENT_HEX = 'e' * DIGEST_LENGTH
DIGEST = f'sha256:{_MATCHING_HEX}'
OTHER_DIGEST = f'sha256:{_DIFFERENT_HEX}'

_PROVENANCE = (
    ('dataset', 'synthetic'),
    ('dataset_version', 'one'),
    ('record_id', 'SYN-R'),
)
_VERSION = (('schema_version', '1.0'),)
_TASK = (*_VERSION, ('task_id', 'SYN'))
_WORKSPACE = 'harbor/environment/workspace/example.txt'
_EVIDENCE = 'source/evidence/example.md'
_DEPENDENCIES = 'source/evidence/deps.lock'
_SOURCE_ID = 'S1'
_SUCCESS = 'pass'
_INPUT_FIELD = 'input'


def encode(document: object) -> bytes:
    """Encode a document using the JSON subset of JSON and YAML."""
    return json.dumps(document).encode()


def _source_documents() -> dict[str, object]:
    return {
        INPUT: {
            **dict(_VERSION),
            'files': [
                {
                    'source': _WORKSPACE,
                    'destination': 'example.txt',
                    'source_ref': _SOURCE_ID,
                    'sha256': DIGEST,
                },
            ],
        },
        PREPARATION: {
            **dict(_TASK),
            'status': 'prepared',
            'selection_reason': 'Synthetic format example.',
            'ambiguity': 'Which positive values are allowed?',
            'risks': [],
            'evidence_refs': [_EVIDENCE],
            'checks': [],
            'effort_minutes': 1,
            'responsible': 'Curator',
            'recorded_on': '2026-01-01',
            'open_questions': [],
        },
        SOURCE: {
            **dict(_VERSION),
            **dict(_PROVENANCE),
            'project': 'synthetic',
            'payload': {'record': 'unchanged'},
        },
        'source/evidence/sources.yaml': {
            **dict(_VERSION),
            'sources': [
                {
                    'source_id': _SOURCE_ID,
                    'title': 'Synthetic manual',
                    'version': 'one',
                    'locator': 'Section one',
                    'file_ref': _EVIDENCE,
                },
            ],
        },
        _WORKSPACE: 'Synthetic public input.',
        _EVIDENCE: 'Synthetic authority.',
        _DEPENDENCIES: 'Synthetic lock.',
        'harbor/task.toml': 'Synthetic native-task metadata.',
    }


def _reference_documents() -> dict[str, object]:
    return {
        RU: {
            **dict(_TASK),
            'registry_version': 1,
            'units': [
                {
                    'ru_id': 'RU1',
                    'name': 'Synthetic rule',
                    'rule_ref': RULE,
                    'scope': 'Only positive input',
                    'scope_ref': SCOPE,
                    'source_refs': [_SOURCE_ID],
                    'ambiguity': None,
                    'premises': [
                        {'statement': 'Numbers are integral.', 'source_ref': _SOURCE_ID}
                    ],
                    'observable': SHAPE,
                    'mandatory': True,
                    'observation_refs': ['O1'],
                },
            ],
        },
        SHAPE: {
            '$schema': DIALECT,
            '$defs': {'integer': {'type': 'integer'}},
            'type': 'object',
            'properties': {_INPUT_FIELD: {'$ref': '#/$defs/integer'}},
            'required': [_INPUT_FIELD],
        },
        SCOPE: {
            '$schema': DIALECT,
            'type': 'object',
            'properties': {_INPUT_FIELD: {'minimum': 1}},
            'required': [_INPUT_FIELD],
        },
        OBSERVATIONS: {
            'observation_id': 'O1',
            'ru_id': 'RU1',
            'schema_ref': SHAPE,
            'observation': {_INPUT_FIELD: 2, 'private': PRIVATE},
            'gold_verdict': 'F',
            'basis_ref': RULE,
        },
        RULE: 'Synthetic normative rule.',
    }


def _reproduction() -> dict[str, object]:
    baseline = {
        'revision': 'synthetic-baseline',
        'image': 'synthetic:1',
        'dependencies_ref': _DEPENDENCIES,
        'commands': [['python', '-m', 'pytest']],
    }
    return {
        **dict(_TASK),
        'baseline': baseline,
        'fixed': {**baseline, 'revision': 'synthetic-fixed'},
        'control_tests': ['test_control'],
        'target_test': 'test_target',
        'limits': {
            'cpu': 1,
            'memory_mb': 512,
            'timeout_seconds': 20,
            'network': False,
        },
    }


def make_packet() -> dict[str, bytes]:
    """Make an isolated packet with no dependency on the runnable fixture."""
    documents = {
        **_source_documents(),
        **_reference_documents(),
        REPRODUCTION: _reproduction(),
    }
    documents[DELIVERY] = {
        **dict(_TASK),
        'contract_version': '1.0',
        'task_version': 1,
        'sample': 'synthetic',
        'provenance': dict(_PROVENANCE),
        'input_ref': INPUT,
        'preparation_ref': PREPARATION,
        'source_ref': SOURCE,
        'harbor_ref': 'harbor/task.toml',
        'requirement_units_ref': RU,
        'information_policy': {
            'agent': 'allowlist',
            'developer': 'card-only',
            'evaluator': 'full-bundle',
            'agent_private_materials': 'deny',
        },
        'manifest': dict.fromkeys(documents, DIGEST),
    }
    return {path: encode(document) for path, document in documents.items()}


def _checks(log_path: str, target_outcome: str) -> list[dict[str, object]]:
    return [
        {
            'kind': kind,
            'command': ['synthetic-check', kind],
            'exit_code': 0 if outcome == _SUCCESS else 1,
            'outcome': outcome,
            'evidence_ref': log_path,
        }
        for kind, outcome in (
            ('validate', _SUCCESS),
            ('access', _SUCCESS),
            ('baseline_control', _SUCCESS),
            ('fixed_control', _SUCCESS),
            ('baseline_target', target_outcome),
            ('fixed_target', _SUCCESS),
        )
    ]


def record_ready_checks(packet: dict[str, bytes], target_outcome: str) -> str:
    """Attach synthetic check summaries and return their evidence location."""
    log_path = 'source/evidence/checks.log'
    preparation = json.loads(packet[PREPARATION])
    preparation['status'] = 'ready'
    preparation['checks'] = _checks(log_path, target_outcome)
    packet[PREPARATION] = encode(preparation)
    delivery = json.loads(packet[DELIVERY])
    delivery['manifest'][log_path] = DIGEST
    packet[DELIVERY] = encode(delivery)
    packet[log_path] = b'Synthetic record for the readiness checks.'
    return log_path
