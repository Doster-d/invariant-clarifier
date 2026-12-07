#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

readonly ppp_job=PPP_Alekseev_DA epp_job=EPP_Alekseev_DA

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

install_extensions() {
    local extension_ids
    extension_ids=$(run python -c \
        'import json; print("\n".join(json.load(open(".vscode/extensions.json"))["recommendations"]))')
    while IFS= read -r extension; do
        code --install-extension "$extension"
    done <<< "$extension_ids"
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
    run check-jsonschema --schemafile config/schemas/extensions.schema.json \
        .vscode/extensions.json
    run check-jsonschema --builtin-schema vendor.github-workflows \
        .github/workflows/quality.yml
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

find_xelatex() {
    if command -v xelatex > /dev/null; then
        command -v xelatex
        return
    fi
    if [[ "${OS:-}" == Windows_NT ]]; then
        local candidate
        for candidate in \
            "${PROGRAMFILES:-C:/Program Files}/MiKTeX/miktex/bin/x64/xelatex.exe" \
            "${LOCALAPPDATA:-$HOME/AppData/Local}/Programs/MiKTeX/miktex/bin/x64/xelatex.exe"; do
            candidate=$(cygpath -u "$candidate")
            if [[ -x "$candidate" ]]; then
                printf '%s\n' "$candidate"
                return
            fi
        done
    fi
    echo 'XeLaTeX is missing. Install MiKTeX or TeX Live; see docs/SETUP.md.' >&2
    return 1
}

presentation() {
    local tex_engine
    tex_engine=$(find_xelatex)
    (
        cd docs/presentation
        mkdir -p build
        for pass in 1 2; do
            echo "XeLaTeX pass $pass/2"
            "$tex_engine" -synctex=1 -interaction=nonstopmode -halt-on-error \
                -file-line-error -output-directory=build main.tex
        done
    )
}

build_latexmk() (
    local document="$1" job=main
    shift
    case "$document" in
        ppp) job=$ppp_job ;;
        epp) job=$epp_job ;;
    esac
    if ! command -v xelatex > /dev/null; then
        local tex_engine
        tex_engine=$(find_xelatex)
        export PATH="${tex_engine%/*}:$PATH"
    fi
    if ! command -v latexmk > /dev/null; then
        echo 'latexmk is missing; see docs/SETUP.md.' >&2
        return 1
    fi
    if [[ "$document" == epp ]] && ! command -v biber > /dev/null; then
        echo 'Biber is missing; see docs/SETUP.md.' >&2
        return 1
    fi
    local -a engine_options=()
    if [[ "${OS:-}" == Windows_NT && "$(xelatex --version)" == *MiKTeX* ]]; then
        engine_options=(-latexoption=--disable-installer)
    fi
    cd "docs/$document"
    latexmk -xelatex -synctex=1 -interaction=nonstopmode -halt-on-error \
        -file-line-error -outdir=build "${engine_options[@]}" "$@" "$job.tex"
)

docs_check() {
    run --offline rumdl check --enable MD051,MD057 --no-config --no-cache \
        --config 'MD057.absolute-links = "relative_to_roots"' \
        --exclude 'docs/internal,docs/internal/**' \
        ./*.md docs
    run --offline python scripts/zotero_bibliography.py check
    build_latexmk epp -g -Werror
    # latexmk may report a missing \nocite key without failing.
    local biber_status=0
    grep -F -e "WARN - I didn't find a database entry for " -e 'WARN - Duplicate entry key:' \
        -- "docs/epp/build/$epp_job.blg" || biber_status=$?
    if [[ "$biber_status" != 1 ]]; then
        return 1
    fi
    build_latexmk ppp -g -Werror
    build_latexmk presentation -g -Werror
}

editor_document() {
    local tex_root="${PROJECT_TEX_ROOT:-}"
    if [[ -n "$tex_root" && "${OS:-}" == Windows_NT ]]; then
        tex_root=$(cygpath -u -- "$tex_root")
    fi
    if [[ "$tex_root" -ef "docs/ppp/$ppp_job.tex" ]]; then
        build_latexmk ppp
    elif [[ "$tex_root" -ef "docs/epp/$epp_job.tex" ]]; then
        build_latexmk epp
    elif [[ "$tex_root" -ef docs/presentation/main.tex ]]; then
        presentation
    else
        echo "Unsupported LaTeX root: $tex_root. Open docs/ppp/$ppp_job.tex, docs/epp/$epp_job.tex, or docs/presentation/main.tex." >&2
        return 1
    fi
}

doctor() {
    for program in git uv bash make code xelatex latexmk biber; do
        command -v "$program" || echo "$program: MISSING"
    done
    uv python find
    if command -v fc-match > /dev/null; then
        fc-match --format 'Font matched for HSE Sans: %{family}\n' 'HSE Sans'
    fi
}

case "${1:-help}" in
    install) install_project ;;
    setup) install_project; install_extensions ;;
    hooks) install_hooks ;;
    extensions) install_extensions ;;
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
    presentation) presentation ;;
    ppp|epp) build_latexmk "$1" ;;
    docs-check) docs_check ;;
    zotero-sync) run python scripts/zotero_bibliography.py sync ;;
    editor-document) editor_document ;;
    doctor) doctor ;;
    help)
        echo 'Tasks: setup install hooks extensions lint format typecheck test'
        echo '       check-local check audit presentation ppp epp docs-check zotero-sync doctor'
        echo 'Usage: make <task> OR bash scripts/project.sh <task>'
        ;;
    *) echo "Unknown task: $1" >&2; exit 2 ;;
esac
