"""Lay out generated Python checks and their approved CEL siblings."""

from keyword import iskeyword
from pathlib import PurePosixPath
from types import MappingProxyType
from unicodedata import normalize

from invariant_clarification.domain.candidates import OracleCandidate

CEL_SUFFIXES = MappingProxyType(
    {
        'applicability': '.applicability.cel',
        'sufficiency': '.sufficiency.cel',
        'predicate': '.predicate.cel',
    },
)


def python_identifier(name: str) -> bool:
    """Accept only names Python can use without normalization or keyword conflicts."""
    normalized = normalize('NFKC', name)
    return name == normalized and name.isidentifier() and not iskeyword(name)


def cel_siblings(candidate: OracleCandidate) -> tuple[tuple[str, bytes], ...]:
    """Return the file suffix and exact expression bytes for every CEL role."""
    return (
        (CEL_SUFFIXES['applicability'], candidate.applicability_expression.encode()),
        (CEL_SUFFIXES['sufficiency'], candidate.sufficiency_expression.encode()),
        (CEL_SUFFIXES['predicate'], candidate.predicate_expression.encode()),
    )


def generated_files(
    test_path: PurePosixPath, wrapper: str, candidate: OracleCandidate
) -> MappingProxyType[str, bytes]:
    """Pair a rendered wrapper with the approved expressions beside it."""
    files = {test_path.as_posix(): wrapper.encode()}
    files.update(
        (test_path.with_suffix(suffix).as_posix(), expression)
        for suffix, expression in cel_siblings(candidate)
    )
    return MappingProxyType(files)
