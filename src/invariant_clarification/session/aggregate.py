"""Deterministic candidate selection and clarification session state."""

from collections.abc import Sequence
from uuid import uuid4

from invariant_clarification.domain.errors import fail
from invariant_clarification.domain.validation import required_string
from invariant_clarification.models import OracleCandidate, Property
from invariant_clarification.session.properties import SessionIdentity
from invariant_clarification.session.selection_ops import SelectionMixin
from invariant_clarification.session.serialization import SerializationMixin


class ClarificationSession(SelectionMixin, SessionIdentity, SerializationMixin):
    """Hold one deterministic clarification session."""

    def __init__(
        self,
        *,
        project_id: str,
        session_id: str,
        property_spec: Property,
        candidates: Sequence[OracleCandidate],
    ) -> None:
        """Create a new session at revision zero."""
        self._project_id = required_string(project_id, 'project_id')
        self._session_id = required_string(session_id, 'session_id')
        if not candidates:
            fail(ValueError, 'candidates required')
        candidate_ids = tuple(candidate.candidate_id for candidate in candidates)
        if len(set(candidate_ids)) != len(candidate_ids):
            fail(ValueError, 'unique candidate IDs required')
        self._property_spec = property_spec
        self._candidates = tuple(candidates)
        self._revision = 0
        self._questions = ()
        self._evaluated_observations = ()
        self._decisions = ()
        self._approvals = ()
        self._source_references = ()
        self._current_question = None


def new_session_id() -> str:
    """Return a unique session identifier for callers without one."""
    return str(uuid4())
