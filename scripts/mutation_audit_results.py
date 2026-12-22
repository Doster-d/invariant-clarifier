"""Collect native mutation evidence and distinguish verdicts from execution errors."""

import json
import shutil
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from fnmatch import filter as filter_mutants
from pathlib import Path

from mutation_audit_io import ENCODING, Audit, AuditError, write_json

PYTEST_INTERNAL_ERROR = 3
MUTANT_SEPARATOR = '__mutmut_'
KILLED = 'killed'
SURVIVED = 'survived'
INTERNAL_ERROR = 'pytest internal error'
EXECUTION_ERRORS = (
    'timeout',
    'suspicious',
    'segfault',
    'check was interrupted by user',
    INTERNAL_ERROR,
)
REQUIRED_META_MAPS = frozenset(
    (
        'exit_code_by_key',
        'durations_by_key',
        'estimated_durations_by_key',
    )
)
SPAN_META_MAPS = ('source_span_by_key', 'removed_span_by_key')
ALLOWED_META_MAPS = REQUIRED_META_MAPS.union(
    SPAN_META_MAPS, ('hash_by_function_name', 'type_check_error_by_key')
)
SOURCE_SPAN_FIELDS = 4

type Statuses = dict[str, str]
type ExitCodes = dict[str, int | None]


def _select(statuses: Statuses, patterns: list[str]) -> tuple[Statuses, list[str]]:
    """Track every unmatched selector, not just an empty union of matches."""
    if not patterns:
        return statuses, []
    selected = {}
    unmatched = []
    for pattern in patterns:
        matches = filter_mutants(statuses, pattern)
        if matches:
            selected.update((key, statuses[key]) for key in matches)
        else:
            unmatched.append(pattern)
    return selected, unmatched


def _score(counts: Counter[str], selected: int) -> dict[str, object]:
    killed = counts[KILLED]
    scored = killed + counts[SURVIVED]
    return {
        'pytest_internal_errors': counts[INTERNAL_ERROR],
        'all_selected_scored': bool(selected) and scored == selected,
        'raw_score_killed_over_killed_plus_survived': killed / scored
        if scored
        else None,
        'mutant_execution_errors': sum(counts[status] for status in EXECUTION_ERRORS),
    }


def _target_names(keys: Iterable[str]) -> set[str]:
    return {key.split(MUTANT_SEPARATOR)[0] for key in keys}


def _read_statuses(report: Path, codes: ExitCodes) -> Statuses:
    statuses = {}
    for line in report.read_text(encoding=ENCODING).splitlines():
        key, sep, status = line.strip().partition(': ')
        if (
            sep
            and key.startswith('invariant_clarification.')
            and MUTANT_SEPARATOR in key
        ):
            # Mutmut labels pytest's internal errors "killed"; they are not verdicts.
            statuses[key] = (
                INTERNAL_ERROR if codes.get(key) == PYTEST_INTERNAL_ERROR else status
            )
    return statuses


@dataclass
class _Metadata:
    """Recover usable Mutmut 3.10 metadata without letting a damaged file hide it."""

    root: Path
    codes: ExitCodes = field(default_factory=dict)
    errors: list[dict[str, str]] = field(default_factory=list)

    def recover(self, files: list[str]) -> None:
        """Quarantine corrupt metadata in the disposable tree before native reports."""
        for source in files:
            relative = Path('mutants') / f'{source}.meta'
            try:
                self.codes.update(self._read(self.root / relative))
            except FileNotFoundError as error:
                self.errors.append({'path': relative.as_posix(), 'error': str(error)})
            except (AuditError, OSError, ValueError) as error:
                self.errors.append({'path': relative.as_posix(), 'error': str(error)})
                self._quarantine(relative)

    def _read(self, meta: Path) -> ExitCodes:
        payload = json.loads(meta.read_bytes())
        if (
            not isinstance(payload, dict)
            or not REQUIRED_META_MAPS <= payload.keys() <= ALLOWED_META_MAPS
        ):
            msg = 'unexpected Mutmut metadata fields'
            raise AuditError(msg)
        if not all(isinstance(mapping, dict) for mapping in payload.values()):
            msg = 'Mutmut metadata fields must be JSON objects'
            raise AuditError(msg)
        for span_field in SPAN_META_MAPS:
            self._validate_spans(payload.get(span_field, {}))
        codes = payload['exit_code_by_key']
        self._validate_codes(codes)
        return codes

    def _validate_codes(self, codes: dict[str, object]) -> None:
        for code in codes.values():
            if code is None:
                continue
            if isinstance(code, bool) or not isinstance(code, int):
                msg = 'mutant exit codes must be integers or null'
                raise AuditError(msg)

    def _validate_spans(self, spans: dict[str, object]) -> None:
        for span in spans.values():
            valid_shape = isinstance(span, list) and len(span) == SOURCE_SPAN_FIELDS
            if not valid_shape or not all(
                isinstance(position, int) and not isinstance(position, bool)
                for position in span
            ):
                msg = 'invalid mutant source span'
                raise AuditError(msg)

    def _quarantine(self, relative: Path) -> None:
        meta = self.root / relative
        try:
            meta.rename(meta.with_suffix('.unreadable'))
        except OSError as error:
            self.errors.append({'path': relative.as_posix(), 'error': str(error)})


@dataclass(frozen=True)
class MutationResult:
    """Finalize the summary using the decorated targets verified before mutation."""

    statuses: Statuses
    summary: dict[str, object]

    @classmethod
    def from_statuses(cls, statuses: Statuses, patterns: list[str]) -> 'MutationResult':
        """Count observed verdicts independently from the selected mutant set."""
        selected, unmatched = _select(statuses, patterns)
        counts = Counter(selected.values())
        return cls(
            statuses,
            {
                'generated': len(statuses),
                'selected': len(selected),
                'unmatched_patterns': unmatched,
                'all_statuses': dict(Counter(statuses.values())),
                'selected_statuses': dict(counts),
                **_score(counts, len(selected)),
            },
        )

    def record_run(self, mutmut_exit: int, targets: set[str]) -> None:
        """Attach completeness for the decorated targets verified before the run."""
        missing = sorted(targets - _target_names(self.statuses))
        unscored = sorted(
            targets
            - _target_names(
                key
                for key, status in self.statuses.items()
                if status in (SURVIVED, KILLED)
            )
        )
        self.summary.update(
            mutmut_exit=mutmut_exit,
            requirements_without_mutants=missing,
            requirements_without_verdicts=unscored,
        )

    def finish(self, output: Path, mutmut_exit: int, patterns: list[str]) -> int:
        """Persist the final export status and return the audit verdict."""
        if not self.summary['survivor_diffs_complete']:
            self.summary['report_errors'] = True
        write_json(output / 'summary.json', self.summary)
        failures = (
            self.summary['requirements_without_mutants'],
            self.summary['requirements_without_verdicts'] and not patterns,
            self.summary['report_errors'],
            self.summary['mutant_execution_errors'],
            self.summary['unmatched_patterns'],
            not self.summary['all_selected_scored'],
        )
        return mutmut_exit or int(any(failures))


@dataclass(frozen=True)
class MutationReports:
    """Export native results before summarizing a complete or interrupted run."""

    audit: Audit
    tool: str
    files: list[str]

    def collect(self, patterns: list[str], mutmut_exit: int, targets: set[str]) -> int:
        """Recover metadata before calling native exports and diff rendering."""
        metadata = _Metadata(self.audit.work)
        metadata.recover(self.files)
        native_errors = self._export_native()
        statuses = _read_statuses(self.audit.output / 'results-all.log', metadata.codes)
        self._write_mutants(statuses, metadata.codes)
        report = MutationResult.from_statuses(statuses, patterns)
        report.summary.update(
            metadata_errors=metadata.errors,
            survivor_diffs_complete=False,
            report_errors=any(
                (
                    metadata.errors,
                    native_errors,
                    statuses.keys() != metadata.codes.keys(),
                )
            ),
        )
        report.record_run(mutmut_exit, targets)
        write_json(self.audit.output / 'summary.json', report.summary)
        report.summary['survivor_diffs_complete'] = not self._survivor_diffs(statuses)
        return report.finish(self.audit.output, mutmut_exit, patterns)

    def _export_native(self) -> bool:
        result_status = self.audit.run(
            'results-all', self.tool, 'results', '--all', 'true', required=False
        )
        export_status = self.audit.run(
            'export-cicd-stats', self.tool, 'export-cicd-stats', required=False
        )
        stats = self.audit.work / 'mutants/mutmut-cicd-stats.json'
        if stats.is_file():
            shutil.copyfile(stats, self.audit.output / stats.name)
        return bool(result_status or export_status or not stats.is_file())

    def _write_mutants(self, statuses: Statuses, exit_codes: ExitCodes) -> None:
        write_json(
            self.audit.output / 'mutants.json',
            {
                key: {'status': status, 'exit_code': exit_codes.get(key)}
                for key, status in statuses.items()
            },
        )

    def _survivor_diffs(self, statuses: Statuses) -> bool:
        (self.audit.output / 'survivors').mkdir()
        errors = False
        for key, status in statuses.items():
            if status == SURVIVED:
                status_code = self.audit.run(
                    f'survivors/{key}.diff', self.tool, 'show', key, required=False
                )
                errors = bool(status_code) or errors
        return errors
