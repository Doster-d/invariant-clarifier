"""Verify evaluator stage history and compatibility with legacy entries."""

from typing import cast

import pytest
from reqstool_python_decorators.decorators.decorators import SVCs

from invariant_clarification.domain.enums import Verdict
from invariant_clarification.domain.evaluation import Evaluation

_CANDIDATE_ID = 'C1'
_VERDICT = 'verdict'
_APPLICABLE = 'applicable'
_SUFFICIENT = 'sufficient'
_TRUE_OR_UNKNOWN = (
    (True, True),
    (True, None),
    (None, True),
    (None, None),
)
_INSUFFICIENT = (
    (True, False),
    (True, None),
    (None, False),
    (None, None),
)


@pytest.mark.parametrize(
    (_VERDICT, 'allowed_flags'),
    [
        (Verdict.P, _TRUE_OR_UNKNOWN),
        (Verdict.F, _TRUE_OR_UNKNOWN),
        (Verdict.U, _INSUFFICIENT),
        (Verdict.NA, ((False, None), (None, None))),
        (Verdict.ERROR, _TRUE_OR_UNKNOWN),
    ],
)
@pytest.mark.parametrize(_APPLICABLE, [True, False, None])
@pytest.mark.parametrize(_SUFFICIENT, [True, False, None])
@SVCs('invariant-clarification:SVC_CORE_0005')
def test_restored_verdict_stage_matrix(
    verdict: Verdict,
    allowed_flags: tuple[tuple[bool | None, bool | None], ...],
    *,
    applicable: bool | None,
    sufficient: bool | None,
) -> None:
    """Accept only known flags consistent with CEL's stage order and verdict."""
    source = {
        'candidate_id': _CANDIDATE_ID,
        _VERDICT: verdict.value,
        _APPLICABLE: applicable,
        _SUFFICIENT: sufficient,
    }
    if (applicable, sufficient) not in allowed_flags:
        with pytest.raises(ValueError, match=_VERDICT):
            Evaluation.from_dict(source)
        return

    restored = Evaluation.from_dict(source)
    assert (restored.verdict, restored.applicable, restored.sufficient) == (
        verdict,
        applicable,
        sufficient,
    )


@pytest.mark.parametrize(_VERDICT, list(Verdict))
@SVCs('invariant-clarification:SVC_CORE_0005')
def test_legacy_verdict_can_omit_both_flags(verdict: Verdict) -> None:
    """Legacy entries do not invent facts about completed CEL stages."""
    restored = Evaluation.from_dict(
        {'candidate_id': _CANDIDATE_ID, _VERDICT: verdict.value}
    )

    assert restored.verdict is verdict
    assert (restored.applicable, restored.sufficient) == (None, None)


def test_constructor_rejects_inconsistent_verdict() -> None:
    """Reject contradictory flags before a directly constructed result can be used."""
    with pytest.raises(ValueError, match=_VERDICT):
        Evaluation(_CANDIDATE_ID, Verdict.P, applicable=False)


@pytest.mark.parametrize(
    (_VERDICT, _APPLICABLE, _SUFFICIENT, 'field'),
    [
        ('P', True, True, _VERDICT),
        (Verdict.P, 1, True, _APPLICABLE),
        (Verdict.P, True, float(0), _SUFFICIENT),
    ],
)
def test_evaluation_rejects_non_typed_fields(
    verdict: object,
    applicable: object,
    sufficient: object,
    field: str,
) -> None:
    """Reject values that merely compare equal to a verdict or a stage flag."""
    with pytest.raises(TypeError, match=field):
        Evaluation(
            _CANDIDATE_ID,
            cast(Verdict, verdict),
            applicable=cast(bool, applicable),
            sufficient=cast(bool, sufficient),
        )
