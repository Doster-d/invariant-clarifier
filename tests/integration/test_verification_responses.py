"""Exercise verification response types independently of stored snapshots."""

import json
import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs
from tests.integration import native_gate_fixtures as native_gate
from tests.integration import workspace_fixtures as fixtures

from invariant_clarification.domain import enums, errors
from invariant_clarification.persistence.sqlite import SessionStore
from invariant_clarification.service import LocalVerificationService, models

preparation = native_gate.preparation

_JSON_MODE = 'json'
_MODE = 'evidence_mode'
_VERIFICATION = 'verification_set'
_AUTHORIZATION = 'authorization'
_LOCAL_G2 = 'g2_authorization'
_DEMO = 'demo'
_NATIVE = 'native'
_CANDIDATE = 'candidate'
_WRAPPER = 'wrapper'


def _replace_snapshot(
    database: Path, state: models.StateResponse, snapshot: dict[str, object]
) -> None:
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute(
            'UPDATE project_artifact_revisions SET snapshot = ? '
            'WHERE session_id = ? AND revision = ?',
            (json.dumps(snapshot), state.session_id, state.session_revision),
        )


@SVCs('invariant-clarification:SVC_CORE_APP_0003.2')
def test_demo_response_survives_legacy_snapshot(workspace: fixtures.Workspace) -> None:
    """Keep the old snapshot readable without projecting private metadata."""
    service = workspace.service()
    issued = fixtures.submit_check(
        service, fixtures.approve_rule(service), fixtures.FIRST_CHECK
    )
    grant = issued.authorization
    assert grant is not None
    assert grant.evidence_mode == _DEMO
    assert isinstance(grant.prepared_checks[0], models.PassingPreparedCheckResponse)
    _extend_legacy_snapshot(workspace.database, issued, grant)

    reopened = workspace.service().open_project()
    assert (reopened.authorization, reopened.verification_set) == (
        grant,
        issued.verification_set,
    )
    local_g2 = next(
        record for record in reopened.artifact_results if record.kind == _LOCAL_G2
    )
    assert (
        service.check_readiness().evidence_mode,
        reopened.readiness.evidence_mode,
        reopened.readiness.ready,
        local_g2.payload[_MODE],
    ) == (_DEMO, _DEMO, True, _DEMO)


def _extend_legacy_snapshot(
    database: Path, issued: models.StateResponse, grant: models.AuthorizationResponse
) -> None:
    snapshot = SessionStore(database).load_artifacts(issued.session_id)
    assert snapshot[_AUTHORIZATION] == grant.model_dump(
        mode=_JSON_MODE, exclude={_MODE}
    )
    verification = snapshot[_VERIFICATION]
    assert isinstance(verification, dict)
    assert verification == issued.verification_set.model_dump(mode=_JSON_MODE)
    verification['private_metadata'] = 'not a response field'
    _replace_snapshot(database, issued, snapshot)


@SVCs(
    'invariant-clarification:SVC_CORE_APP_0001.4',
    'invariant-clarification:SVC_CORE_APP_0003.2',
)
def test_native_response_keeps_reference(
    workspace: fixtures.Workspace, preparation: native_gate.Preparation
) -> None:
    """Distinguish trusted native outcomes even before G2 is issued."""
    assert (
        preparation.approved.authorization,
        preparation.approved.readiness.ready,
        preparation.approved.readiness.evidence_mode,
    ) == (None, False, _NATIVE)
    issued = preparation.publish()
    reopened = workspace.service()
    restored = reopened.open_project()
    assert (restored.readiness.ready, reopened.check_readiness().evidence_mode) == (
        True,
        _NATIVE,
    )
    grant = restored.authorization
    assert grant is not None
    assert (grant, grant.evidence_mode) == (issued.authorization, _NATIVE)
    assert isinstance(grant.prepared_checks[0], models.ExpectedMismatchCheckResponse)
    _assert_native_snapshot(workspace.database, restored)


def _assert_native_snapshot(database: Path, state: models.StateResponse) -> None:
    snapshot = SessionStore(database).load_artifacts(state.session_id)
    verification = state.verification_set.model_dump(mode=_JSON_MODE)
    assert (
        snapshot[_VERIFICATION],
        'property_id' in verification[_CANDIDATE],
        'property_id' in verification[_WRAPPER][_CANDIDATE],
    ) == (verification, False, False)
    stored_grant = snapshot[_AUTHORIZATION]
    assert isinstance(stored_grant, dict)
    assert _MODE not in stored_grant
    encoded = json.dumps(snapshot[_VERIFICATION], sort_keys=True).encode()
    records = {record.kind: record for record in state.artifact_results}
    assert (
        records['verification'].payload['verification_sha256']
        == sha256(encoded).hexdigest()
    )
    assert (
        _MODE in records[_AUTHORIZATION].payload,
        records[_LOCAL_G2].payload[_MODE],
    ) == (False, _NATIVE)


def test_wire_roundtrip_restores_domain_enums(tmp_path: Path) -> None:
    """Encode stable strings and parse them as closed domain types."""
    wire = fixtures.approve_rule(
        LocalVerificationService(tmp_path / 'service.sqlite3')
    ).model_dump(mode=_JSON_MODE)
    restored = models.StateResponse.model_validate(wire)
    assert restored.property_spec.status is enums.PropertyStatus.APPROVED
    assert restored.decisions[-1].answer is enums.ClarificationAnswer.ACCEPT
    verdicts = restored.evaluated_observations[0].evaluations
    assert {type(evaluation.verdict) for evaluation in verdicts} == {enums.Verdict}
    decision = wire['decisions'][-1]
    assert (wire['property_spec']['status'], decision['answer']) == (
        'approved',
        'accept',
    )
    evaluations = wire['evaluated_observations'][0]['evaluations']
    assert {entry['verdict'] for entry in evaluations} == {'P', 'F'}


class TestStoredVerification:
    """A damaged stored verification is not a request for a new draft."""

    @pytest.mark.parametrize(
        ('path', 'bad_value'),
        [
            ((_VERIFICATION,), []),
            ((_VERIFICATION, 'requirement_revision'), None),
            ((_VERIFICATION, 'requirement_revision', 'interpretation'), []),
            ((_VERIFICATION, 'property'), False),
            ((_VERIFICATION, _CANDIDATE), []),
            ((_VERIFICATION, _WRAPPER), ''),
            ((_VERIFICATION, _WRAPPER, _CANDIDATE), []),
            ((_VERIFICATION, _WRAPPER, 'generated_set_revision'), True),
            ((_VERIFICATION, 'svc_ids'), 'SVC_CORE_APP_0001'),
        ],
    )
    def test_reopen_rejects_malformed_verification(
        self, tmp_path: Path, path: tuple[str, ...], bad_value: object
    ) -> None:
        """Reject corrupt stored shapes rather than hiding them in a rebuilt draft."""
        database = tmp_path / 'service.sqlite3'
        self._damage(database, path, bad_value)
        with pytest.raises(errors.StoredStateError) as error:
            LocalVerificationService(database).open_project()
        assert isinstance(error.value.__cause__, (TypeError, ValueError))

    def _damage(self, database: Path, path: tuple[str, ...], bad_value: object) -> None:
        state = LocalVerificationService(database).open_project()
        snapshot = SessionStore(database).load_artifacts(state.session_id)
        record: object = snapshot
        for member in path[:-1]:
            assert isinstance(record, dict)
            record = record[member]
        assert isinstance(record, dict)
        record[path[-1]] = bad_value
        _replace_snapshot(database, state, snapshot)
