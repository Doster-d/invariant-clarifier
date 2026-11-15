#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

run() {
    uv run --locked "$@"
}

install_hooks() {
    run pre-commit install
}

install_project() {
    if [[ ! -e .git ]]; then
        git init --initial-branch=main
    fi
    uv sync --locked
    install_hooks
}

lint() {
    run ruff check .
    run ruff format --check .
    run flake8 src tests
    run shellcheck scripts/project.sh
}

check_local() {
    uv lock --check
    # Include untracked files as well as the index. NUL delimiters preserve spaces.
    git -c core.quotePath=false ls-files --cached --others --exclude-standard -z |
        xargs -0 -r uv run --locked pre-commit run --hook-stage pre-commit --files
    run ty check
    run deptry src
    run vulture
    if git rev-parse --verify HEAD > /dev/null 2>&1; then
        run cz check --rev-range HEAD
    fi
    run pytest
}

audit() {
    mkdir -p .cache
    uv export --quiet --locked --all-groups --no-emit-project \
        --format requirements-txt --output-file .cache/audit-requirements.txt
    run pip-audit --disable-pip --no-deps \
        --requirement .cache/audit-requirements.txt --progress-spinner off
}

doctor() {
    for program in git uv bash make code xelatex; do
        command -v "$program" || echo "$program: MISSING"
    done
    uv python find
    if command -v fc-match > /dev/null; then
        fc-match --format 'Font matched for HSE Sans: %{family}\n' 'HSE Sans'
    fi
}

case "${1:-help}" in
    install) install_project ;;
    hooks) install_hooks ;;
    lint) lint ;;
    format)
        run ruff check --fix .
        run ruff format .
        run rumdl fmt .
        ;;
    typecheck) run ty check ;;
    test) run pytest ;;
    check-local) check_local ;;
    check) check_local; audit ;;
    audit) audit ;;
    doctor) doctor ;;
    help)
        echo 'Tasks: install hooks lint format typecheck test'
        echo '       check-local check audit doctor'
        echo 'Usage: make <task> OR bash scripts/project.sh <task>'
        ;;
    *) echo "Unknown task: $1" >&2; exit 2 ;;
esac
