"""Seed representative older clarification snapshots for integration tests."""

import json
import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path

from tests.unit.fixtures import (
    make_candidate,
    make_candidates,
    make_property,
    question_for,
)

from invariant_clarification import (
    ClarificationAnswer,
    ClarificationSession,
    Observation,
)
from invariant_clarification.demo import DEFAULT_PROJECT_ID, DEFAULT_SESSION_ID
from invariant_clarification.domain.types import JsonObject
from invariant_clarification.persistence.sqlite import SessionStore

_PROPOSE = ClarificationAnswer.PROPOSE


def store_with_snapshot(
    database: Path, session: ClarificationSession, **fields: object
) -> SessionStore:
    """Use a real SQLite store with a historical variant of its saved state."""
    SessionStore(database).save(session)
    old_snapshot = json.dumps({**session.to_dict(), **fields}, sort_keys=True)
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute(
            'UPDATE session_revisions SET snapshot = ? '
            'WHERE session_id = ? AND revision = ?',
            (old_snapshot, session.session_id, session.revision),
        )
    return SessionStore(database)


def database_dump(database: Path) -> tuple[str, ...]:
    """Return all persisted rows for a before-and-after comparison."""
    with closing(sqlite3.connect(database)) as connection:
        return tuple(connection.iterdump())


def _ask(session: ClarificationSession, numbers: list[int], output: list[int]) -> str:
    example = Observation.from_value({'input': numbers, 'result': output})
    question = session.select_question((example,))
    assert question is not None
    return question.question_id


def _pending_proposals(project_id: str, session_id: str) -> ClarificationSession:
    other = make_candidate('other', 'Allow either list', 'true')
    session = ClarificationSession(
        project_id=project_id,
        session_id=session_id,
        property_spec=make_property(),
        candidates=(*make_candidates(), other),
    )
    session.apply_answer(question_for(session).question_id, ClarificationAnswer.ACCEPT)
    session.apply_answer(
        question_for(session).question_id,
        _PROPOSE,
        proposed_candidate=make_candidate('A', 'Long input', 'size(input) == 4'),
    )
    session.apply_answer(
        _ask(session, [1, 2, 3], [1, 2, 3]),
        _PROPOSE,
        proposed_candidate=make_candidate(
            'B', 'Long input and short output', 'size(input) == 4 && size(result) == 2'
        ),
    )
    # Reject both original survivors. Only A and B disagree on the last example.
    question_id = _ask(session, [1, 3, 3], [1, 3])
    session.apply_answer(question_id, ClarificationAnswer.REJECT)
    session.apply_answer(
        _ask(session, [1, 2, 3, 3], [1, 2, 3]), ClarificationAnswer.DEFER
    )
    return session


def _legacy_candidates(session: ClarificationSession) -> list[JsonObject]:
    # Older versions admitted both proposals even though neither accepted
    # the first input. Their verdicts on all subsequent inputs are unchanged.
    candidates = []
    for candidate in session.candidates:
        if candidate.candidate_id in {'A', 'B'}:
            predicate = f'input[2] == 3 && ({candidate.predicate_expression})'
            adapted = replace(candidate, predicate_expression=predicate)
            candidates.append(adapted.to_dict())
        else:
            candidates.append(candidate.to_dict())
    return candidates


def store_legacy_conflict(
    database: Path, *, project_id: str, session_id: str
) -> SessionStore:
    """Persist a pending question with no active candidate after legacy replay."""
    session = _pending_proposals(project_id, session_id)
    decisions = [
        replace(entry, property_spec=None).to_dict() for entry in session.decisions
    ]
    return store_with_snapshot(
        database, session, candidates=_legacy_candidates(session), decisions=decisions
    )


def store_approval_with_open_question(database: Path) -> tuple[SessionStore, str]:
    """Seed an impossible approval while a later question remains open."""
    other = make_candidate('other', 'Allow either list', 'true')
    session = ClarificationSession(
        project_id=DEFAULT_PROJECT_ID,
        session_id=DEFAULT_SESSION_ID,
        property_spec=make_property(),
        candidates=(*make_candidates(), other),
    )
    earlier = question_for(session)
    session.apply_answer(earlier.question_id, ClarificationAnswer.ACCEPT)
    approved = session.draft()
    approved.approve_rule(
        candidate_id='C2',
        scope=approved.property_spec.scope,
        source='reviewer',
        basis='accepted example',
        question_id=earlier.question_id,
    )
    approved.advance_revision()
    later = question_for(session)
    return (
        store_with_snapshot(
            database,
            approved,
            questions=[entry.to_dict() for entry in session.questions],
            current_question_id=later.question_id,
            evaluated_observations=[
                entry.to_dict() for entry in session.evaluated_observations
            ],
        ),
        approved.session_id,
    )
