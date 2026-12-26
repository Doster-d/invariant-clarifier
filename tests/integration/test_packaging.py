"""Check typing data and headless command startup in the installed package."""
# ruff: noqa: S603
# flake8: noqa: WPS110, WPS210, WPS226

import os
import runpy
import shutil
import subprocess
import sys
import tarfile
from importlib.resources import as_file, files
from pathlib import Path
from zipfile import ZipFile

import pytest
from reqstool_python_decorators.decorators.decorators import Requirements, SVCs


def test_package_contains_typing_marker() -> None:
    """Keep the source layout and package data usable after installation."""
    assert files('invariant_clarification').joinpath('py.typed').is_file()


def test_serve_help_without_runtime_imports(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Display installed CLI help and loopback limits without runtime imports."""
    for module_name in ('fastmcp', 'textual', 'invariant_clarification.tui'):
        monkeypatch.setitem(sys.modules, module_name, None)

    with as_file(files('invariant_clarification').joinpath('cli.py')) as source_path:
        entrypoint = runpy.run_path(str(source_path))['main']
    with pytest.raises(SystemExit) as exited:
        entrypoint(['serve', '--help'])

    assert exited.value.code == 0
    help_text = capsys.readouterr().out
    assert '--database' in help_text
    assert '--host' in help_text
    assert 'loopback' in help_text


_ROOT = Path(__file__).resolve().parents[2]


def _build_distribution(package: str, output: Path) -> None:
    uv = shutil.which('uv')
    if uv is None:
        pytest.skip('uv is required to inspect built distributions')
    subprocess.run(
        [
            uv,
            'build',
            '--sdist',
            '--wheel',
            '--package',
            package,
            '--out-dir',
            str(output),
        ],
        cwd=_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )


def _venv_python(environment: Path) -> Path:
    directory = 'Scripts' if os.name == 'nt' else 'bin'
    executable = 'python.exe' if os.name == 'nt' else 'python'
    return environment / directory / executable


def _install_into_environment(python: Path, *packages: Path) -> None:
    subprocess.run(
        [
            str(python),
            '-m',
            'pip',
            'install',
            '--disable-pip-version-check',
            *(str(package) for package in packages),
        ],
        cwd=_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )


def _install_packages(environment: Path, *packages: Path) -> Path:
    subprocess.run(
        [sys.executable, '-m', 'venv', str(environment)],
        check=True,
        capture_output=True,
        text=True,
    )
    python = _venv_python(environment)
    _install_into_environment(python, *packages)
    return python


def _run_application_runtime_smoke(
    python: Path,
    cwd: Path,
    environment: dict[str, str],
) -> None:
    subprocess.run(
        [
            str(python),
            '-c',
            (
                'from pathlib import Path\n'
                'from invariant_clarification.live import '
                'ClarificationContext, LiveClarificationApp\n'
                'from invariant_clarification.service import '
                'LocalVerificationService, create_mcp_server\n'
                "assert ClarificationContext('installed', 'context').context_id == "
                "'installed'\n"
                "create_mcp_server(LocalVerificationService(Path('runtime.sqlite3')))\n"
                'assert LiveClarificationApp is not None\n'
            ),
        ],
        cwd=cwd,
        env=environment,
        check=True,
        capture_output=True,
        text=True,
    )


def _run_research_cli(
    console: Path,
    cwd: Path,
    environment: dict[str, str],
) -> None:
    for command in (('--help',), ('task', 'schemas')):
        subprocess.run(
            [str(console), *command],
            cwd=cwd,
            env=environment,
            check=True,
            capture_output=True,
            text=True,
        )


def _console(environment: Path, name: str) -> Path:
    directory = 'Scripts' if os.name == 'nt' else 'bin'
    suffix = '.exe' if os.name == 'nt' else ''
    return environment / directory / f'{name}{suffix}'


@Requirements('invariant-clarification:CORE_APP_0006')
@SVCs('invariant-clarification:SVC_CORE_APP_0006')
def test_distribution_boundaries_are_explicit(tmp_path: Path) -> None:  # noqa: PLR0915
    """Keep application and research artifacts in separate distributions."""
    app_output = tmp_path / 'application'
    research_output = tmp_path / 'research'
    app_output.mkdir()
    research_output.mkdir()
    _build_distribution('invariant-clarification', app_output)
    _build_distribution('invariant-clarification-experiments', research_output)

    app_wheel = next(app_output.glob('*.whl'))
    research_wheel = next(research_output.glob('*.whl'))
    with ZipFile(app_wheel) as archive:
        app_names = archive.namelist()
        assert not any(
            name.startswith(
                ('invariant_clarification_experiments/', 'scripts/experiment_task/')
            )
            for name in app_names
        )
        app_metadata_name = next(
            name for name in app_names if name.endswith('.dist-info/METADATA')
        )
        app_metadata = archive.read(app_metadata_name).decode('utf-8')
        assert 'Requires-Dist: invariant-clarification-experiments' not in app_metadata
    with ZipFile(research_wheel) as archive:
        research_names = archive.namelist()
        assert any(
            name.startswith('invariant_clarification_experiments/')
            for name in research_names
        )
        assert not any(
            name.startswith('invariant_clarification/') for name in research_names
        )
        metadata_name = next(
            name for name in research_names if name.endswith('.dist-info/METADATA')
        )
        metadata = archive.read(metadata_name).decode('utf-8')
        assert 'Requires-Dist: invariant-clarification==0.1.0' in metadata

    app_sdist = next(app_output.glob('*.tar.gz'))
    with tarfile.open(app_sdist) as archive:
        app_sdist_names = archive.getnames()
        assert not any(
            'invariant_clarification_experiments' in name
            or 'scripts/experiment_task' in name
            for name in app_sdist_names
        )
        app_info_name = next(
            name for name in app_sdist_names if name.endswith('PKG-INFO')
        )
        app_info = archive.extractfile(app_info_name)
        assert app_info is not None
        app_metadata = app_info.read().decode('utf-8')
        assert 'Name: invariant-clarification\n' in app_metadata
        assert 'Requires-Dist: invariant-clarification-experiments' not in app_metadata

    research_sdist = next(research_output.glob('*.tar.gz'))
    with tarfile.open(research_sdist) as archive:
        research_sdist_names = archive.getnames()
        assert any(
            'src/invariant_clarification_experiments/' in name
            for name in research_sdist_names
        )
        assert not any(
            name.endswith('/invariant_clarification/')
            or '/invariant_clarification/' in name
            for name in research_sdist_names
        )
        research_info_name = next(
            name for name in research_sdist_names if name.endswith('PKG-INFO')
        )
        research_info = archive.extractfile(research_info_name)
        assert research_info is not None
        research_metadata = research_info.read().decode('utf-8')
        assert 'Name: invariant-clarification-experiments\n' in research_metadata
        assert 'Requires-Dist: invariant-clarification==0.1.0' in research_metadata

    clean_environment = {
        key: value
        for key, value in os.environ.items()
        if key not in {'PYTHONHOME', 'PYTHONPATH'}
    }
    app_environment = tmp_path / 'app-environment'
    research_environment = tmp_path / 'research-environment'
    app_python = _install_packages(app_environment, app_wheel)
    subprocess.run(
        [str(_console(app_environment, 'invariant-clarifier')), '--help'],
        cwd=tmp_path,
        env=clean_environment,
        check=True,
        capture_output=True,
        text=True,
    )
    _run_application_runtime_smoke(app_python, tmp_path, clean_environment)

    _install_packages(research_environment, app_wheel, research_wheel)
    _run_research_cli(
        _console(research_environment, 'ic-experiment'),
        tmp_path,
        clean_environment,
    )

    app_sdist_environment = tmp_path / 'app-sdist-environment'
    research_sdist_environment = tmp_path / 'research-sdist-environment'
    app_sdist_python = _install_packages(app_sdist_environment, app_sdist)
    subprocess.run(
        [str(_console(app_sdist_environment, 'invariant-clarifier')), '--help'],
        cwd=tmp_path,
        env=clean_environment,
        check=True,
        capture_output=True,
        text=True,
    )
    _run_application_runtime_smoke(
        app_sdist_python,
        tmp_path,
        clean_environment,
    )

    _install_packages(
        research_sdist_environment,
        app_sdist,
        research_sdist,
    )
    _run_research_cli(
        _console(research_sdist_environment, 'ic-experiment'),
        tmp_path,
        clean_environment,
    )
