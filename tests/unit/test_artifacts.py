"""Verify the standalone immutable artifact record contract."""

from invariant_clarification.persistence.artifacts import ArtifactRecord

_CHECK = 'check'


def test_artifact_detaches_nested_input() -> None:
    """Changes to the caller's payload cannot change the named revision."""
    entries = [{_CHECK: 'baseline'}]
    record = ArtifactRecord(
        artifact_id='verification-1',
        kind='verification',
        project_id='project-1',
        session_id='session-1',
        revision=2,
        source_verification_set_revision=1,
        status='committed',
        payload={'entries': entries},
    )

    entries[0][_CHECK] = 'edited after construction'
    entries.append({_CHECK: 'added later'})

    assert record.revision_id == 'verification-1:2'
    assert record.payload == {'entries': [{_CHECK: 'baseline'}]}
