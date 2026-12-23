"""Run the Linux mutation audit in a disposable copy with its own environment."""

import argparse
import json
import shutil
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

import mutation_audit_io as io
import mutation_audit_requirements as requirements
from mutation_audit_results import MutationReports

REPO = Path(__file__).resolve().parents[1]
FAST = 'fast'
FULL = 'full'
MUTMUT = '3.10.0'
REQSTOOL = '0.0.9'
MUTATION_TEST_ARGS = ('--ignore=tests/unit/test_core_import_boundary.py',)
UNIT_TEST_DIR = 'tests/unit'
FAST_TIMEOUT = 600
FULL_TIMEOUT = 2700
LOCK_TIMEOUT = 180
PREFLIGHT_TIMEOUT = 120
SELECTION_OPTIONS = (
    ('--module', 'add package-relative .py file'),
    ('--only', 'replace module set; repeatable'),
    ('--test', 'replace test paths; repeatable'),
    ('--include', 'explicit untracked .py source or fixture under src/ or tests/'),
    ('--mutant', 'limit tested mutant IDs or globs'),
)
FAST_MODULES = (
    'oracle/evaluator.py',
    'oracle/_cel.py',
    'session/selection.py',
    'session/aggregate.py',
    'session/answers.py',
    'session/selection_ops.py',
    'session/record_payload.py',
    'session/_history_links.py',
    'session/_selection_history.py',
)
FULL_MODULES = (
    *FAST_MODULES,
    'domain/evaluation.py',
    'domain/validation.py',
    'session/records.py',
    'session/serialization.py',
    'session/approval.py',
    'session/binding.py',
    'session/replay.py',
    'persistence/_session_snapshots.py',
    'persistence/_snapshot_payloads.py',
    'persistence/workspace/_git.py',
    'persistence/workspace/_native_artifacts.py',
    'integrations/specmgr/_markdown.py',
)
BASE_TESTS = (
    UNIT_TEST_DIR,
    'tests/integration/test_demo.py',
    'tests/integration/test_legacy_decisions.py',
)
FULL_TESTS = (
    *BASE_TESTS,
    'tests/integration/test_decision_context.py',
    'tests/integration/test_revision_history.py',
    'tests/integration/test_session_lineage.py',
    'tests/integration/test_storage.py',
    'tests/integration/test_storage_coherent_read.py',
    'tests/integration/test_storage_journal.py',
    'tests/integration/test_storage_journal_recovery.py',
    'tests/integration/test_stored_session_history.py',
    'tests/integration/test_workspace_artifact_repository.py',
    'tests/integration/test_workspace_contention.py',
    'tests/integration/test_workspace_git_io.py',
    'tests/integration/test_workspace_write_rejection.py',
    'tests/integration/test_native_workspace_policy.py',
    'tests/integration/test_native_workspace_recovery.py',
    'tests/integration/test_native_workspace_writes.py',
    'tests/integration/test_native_proof_restore.py',
)
FAST_TESTS = (
    'tests/unit/test_evaluation.py',
    'tests/unit/test_selection.py',
    'tests/unit/test_records.py',
    'tests/unit/test_session.py',
    'tests/unit/test_session_snapshot.py',
    'tests/unit/test_core_acceptance.py',
    'tests/unit/test_approval.py',
    'tests/unit/test_answers.py',
    'tests/unit/test_evaluation_stages.py',
    'tests/unit/test_cel_cache.py',
    'tests/unit/test_cel_errors.py',
    'tests/unit/test_record_scores.py',
    'tests/unit/test_restore_context_survivors.py',
    'tests/unit/test_snapshot_contract_survivors.py',
    'tests/unit/test_session_history.py',
    'tests/unit/test_unsplit_history.py',
    'tests/unit/test_session_transitions.py',
    'tests/unit/test_mutation_strength_answers.py',
    'tests/unit/test_mutation_strength_oracle.py',
    'tests/unit/test_mutation_strength_snapshots.py',
    'tests/integration/test_demo.py',
)

# Run in the locked scratch interpreter before editing the source and once after.
VERIFY = """\
import json
import sys
from functools import reduce
from importlib import import_module
from importlib.metadata import version
from reqstool_python_decorators.decorators.decorators import Requirements

def probe():
    pass

assert version('mutmut') == sys.argv[1]
assert version('reqstool-python-decorators') == sys.argv[2]
args = ('audit:ID1', 'audit:ID2')
assert Requirements(*args)(probe) is probe
assert vars(probe) == {'requirements': args}
for module, declarations in json.loads(sys.argv[3]).items():
    owner = import_module(module)
    assert owner.Requirements is Requirements, module
    for name, ids in declarations.items():
        function = reduce(getattr, name.split('.'), owner)
        assert function.requirements == tuple(ids), (module, name)
print('Verified Mutmut', sys.argv[1], 'and Requirements metadata', sys.argv[2])
"""


def positive(raw: str) -> int:
    """Parse a positive worker count or time limit."""
    number = int(raw)
    if number < 1:
        msg = 'expected a positive integer'
        raise argparse.ArgumentTypeError(msg)
    return number


def parse_args() -> argparse.Namespace:
    """Provide versioned defaults and explicit scope overrides."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scope', choices=(FAST, FULL), default=FAST)
    parser.add_argument(
        '--output', type=Path, required=True, help='new artifact directory'
    )
    parser.add_argument('--workers', type=positive, default=2)
    parser.add_argument('--timeout', type=positive, help='seconds for mutmut run')
    for option, description in SELECTION_OPTIONS:
        parser.add_argument(option, action='append', default=[], help=description)
    return parser.parse_args()


@dataclass(frozen=True)
class AuditSelection:
    """Resolve the default or explicitly overridden audit scope."""

    modules: list[str]
    tests: io.TestPaths
    timeout: int
    files: list[str]

    @classmethod
    def from_args(cls, args: argparse.Namespace) -> 'AuditSelection':
        """Retain the requested order while deduplicating modules."""
        defaults = (FAST_MODULES, FAST_TESTS, FAST_TIMEOUT)
        if args.scope == FULL:
            defaults = (FULL_MODULES, FULL_TESTS, FULL_TIMEOUT)
        selected = args.only or defaults[0]
        modules = list(dict.fromkeys((*selected, *args.module)))
        return cls(
            modules,
            args.test or defaults[1],
            args.timeout or defaults[2],
            [(io.PACKAGE / module).as_posix() for module in modules],
        )


def module_name(path: Path) -> str:
    """Convert a scratch source path, relative to the project, to an import name."""
    relative = path.relative_to('src').with_suffix('')
    return '.'.join(relative.parts)


def requirement_targets(metadata: dict[str, requirements.Metadata]) -> set[str]:
    """Translate decorated functions and methods to Mutmut's target names."""
    targets = set()
    for module, names in metadata.items():
        for name in names:
            if '.' in name:
                escaped = name.replace('.', 'ǁ')
                targets.add(f'{module}.xǁ{escaped}')
            else:
                targets.add(f'{module}.x_{name}')
    return targets


@dataclass(frozen=True)
class MutationRun:
    """Provision, validate, and run Mutmut before recovering available evidence."""

    audit: io.Audit
    args: argparse.Namespace
    selection: AuditSelection

    def execute(self) -> int:
        """Run the selected audit and return its final verdict."""
        manifest = self._manifest()
        tool, targets = self._prepare(manifest)
        self._configure()
        status = self.audit.run(
            'mutmut-run',
            tool,
            'run',
            '--max-children',
            str(self.args.workers),
            '--',
            *self.args.mutant,
            timeout=self.selection.timeout,
            required=False,
        )
        return MutationReports(self.audit, tool, self.selection.files).collect(
            self.args.mutant,
            status,
            targets,
        )

    def _manifest(self) -> dict[str, object]:
        snapshot = io.Snapshot(REPO, self.audit.work, self.audit.env)
        tests = self.selection.tests
        if UNIT_TEST_DIR in tests:
            # Add named contracts from the working tree without collecting them twice.
            tests = (*tests, *FAST_TESTS)
        hashes = snapshot.capture(
            self.selection.modules,
            tests,
            self.args.include,
        )
        manifest = {
            'scope': self.args.scope,
            'mutmut': MUTMUT,
            'reqstool': REQSTOOL,
            'modules': self.selection.files,
            'tests': self.selection.tests,
            'test_args': MUTATION_TEST_ARGS,
            'patterns': self.args.mutant,
            'workers': self.args.workers,
            'mutation_timeout_seconds': self.selection.timeout,
            'inputs_sha256': hashes,
        }
        io.write_json(self.audit.output / 'manifest.json', manifest)
        return manifest

    def _prepare(self, manifest: dict[str, object]) -> tuple[str, set[str]]:
        python, tool = self._install_tools()
        targets = self._verify_rewrite(python, manifest)
        self.audit.run(
            'baseline',
            python,
            '-m',
            'pytest',
            '-q',
            *MUTATION_TEST_ARGS,
            *self.selection.tests,
            timeout=PREFLIGHT_TIMEOUT,
        )
        # Create the import root before Python can cache it as missing.
        # Subprocess tests then import the same instrumented tree as Mutmut.
        mutant_sources = self.audit.work / 'mutants/src'
        mutant_sources.mkdir(parents=True)
        self.audit.env['PYTHONPATH'] = str(mutant_sources)
        return tool, targets

    def _install_tools(self) -> tuple[str, str]:
        uv = io.program('uv')
        self.audit.run(
            'source-revision',
            shutil.which('git') or '/usr/bin/git',
            '-C',
            str(REPO),
            'rev-parse',
            'HEAD',
        )
        self.audit.run('uv-version', uv, '--version')
        self.audit.run(
            'sync',
            uv,
            'sync',
            '--locked',
            '--no-install-project',
            timeout=LOCK_TIMEOUT,
        )
        python = str(self.audit.work / '.venv/bin/python')
        tool = str(self.audit.work / '.venv/bin/mutmut')
        self.audit.run(
            'install-mutmut',
            uv,
            'pip',
            'install',
            '--python',
            python,
            f'mutmut=={MUTMUT}',
            timeout=PREFLIGHT_TIMEOUT,
        )
        self.audit.run('python-version', python, '--version')
        return python, tool

    def _verify_rewrite(self, python: str, manifest: dict[str, object]) -> set[str]:
        metadata: dict[str, requirements.Metadata] = {}
        rewritten = self._plan_rewrites(metadata)
        manifest['rewritten_requirements'] = metadata
        io.write_json(self.audit.output / 'manifest.json', manifest)
        verify = ('-c', VERIFY, MUTMUT, REQSTOOL, json.dumps(metadata))
        self.audit.env['PYTHONPATH'] = str(self.audit.work / 'src')
        self.audit.run('verify-original-metadata', python, *verify)
        for path, source in rewritten.items():
            path.write_text(source, encoding=io.ENCODING)
        self.audit.run('verify-transformed-metadata', python, *verify)
        return requirement_targets(metadata)

    def _plan_rewrites(
        self, metadata: dict[str, requirements.Metadata]
    ) -> dict[Path, str]:
        rewritten = {}
        for filename in self.selection.files:
            path = self.audit.work / filename
            source, annotations = requirements.rewrite_requirements(path)
            if annotations:
                rewritten[path] = source
                metadata[module_name(Path(filename))] = annotations
        return rewritten

    def _configure(self) -> None:
        config = self.audit.work / 'pyproject.toml'
        with config.open('rb') as raw:
            if 'mutmut' in tomllib.load(raw).get('tool', {}):
                msg = 'expected a single temporary [tool.mutmut] configuration'
                raise io.AuditError(msg)
        with config.open('a', encoding=io.ENCODING) as raw:
            raw.write('\n[tool.mutmut]\nsource_paths = ["src/"]\n')
            raw.write(f'only_mutate = {json.dumps(self.selection.files)}\n')
            test_selection = json.dumps(self.selection.tests)
            raw.write(f'pytest_add_cli_args_test_selection = {test_selection}\n')
            raw.write(f'pytest_add_cli_args = {json.dumps(MUTATION_TEST_ARGS)}\n')
            raw.write('also_copy = ["scripts/"]\n')
        shutil.copyfile(config, self.audit.output / 'scratch-config.toml')


def main() -> int:
    """Run only on Linux and publish evidence without copying private inputs."""
    args = parse_args()
    if sys.platform != 'linux':
        sys.stderr.write('Mutmut audit requires Linux\n')
        return 2
    output = args.output.resolve()
    try:
        output.mkdir(parents=True)
    except OSError as error:
        sys.stderr.write(f'{error}\n')
        return 2
    try:
        with TemporaryDirectory(prefix='ic-mutation-') as scratch:
            work = Path(scratch)
            return MutationRun(
                io.Audit(work, output, io.environment(work)),
                args,
                AuditSelection.from_args(args),
            ).execute()
    except io.AUDIT_ERRORS as error:
        io.write_json(output / 'failure.json', {'error': str(error)})
        sys.stderr.write(f'{error}\n')
        return 1


if __name__ == '__main__':
    sys.exit(main())
