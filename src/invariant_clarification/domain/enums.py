"""Enumerations used by the clarification core."""

from enum import StrEnum


class CandidateStatus(StrEnum):
    """Lifecycle status of an oracle candidate."""

    ACTIVE = 'active'
    EXCLUDED = 'excluded'
    SELECTED = 'selected'


class Verdict(StrEnum):
    """Possible outcomes of evaluating a candidate oracle."""

    P = 'P'  # noqa: WPS111
    F = 'F'  # noqa: WPS111
    U = 'U'  # noqa: WPS111
    NA = 'NA'
    ERROR = 'ERROR'


class ClarificationAnswer(StrEnum):
    """Responses to a distinguishing observation question."""

    ACCEPT = 'accept'
    REJECT = 'reject'
    DEFER = 'defer'
    PROPOSE = 'propose'


class PropertyStatus(StrEnum):
    """Approval status of a disputed property."""

    OPEN = 'open'
    APPROVED = 'approved'
