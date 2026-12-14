#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

readonly ppp_job=PPP_Alekseev_DA epp_job=EPP_Alekseev_DA plan_job=Individual_Project_Plan_Alekseev_DA
readonly srs_job=SRS_Alekseev_DA

run() {
    uv run --locked "$@"
}

install_post_push_hook() {
    local git_dir hook
    git_dir=$(git rev-parse --git-common-dir)
    hook="$git_dir/hooks/post-push"
    if [[ -e "$hook" || -L "$hook" ]] &&
        ! grep -Fq 'scripts/git-hooks/post-push' "$hook"; then
        echo "Refusing to overwrite existing post-push hook: $hook." >&2
        return 1
    fi
    cat > "$hook" <<'EOF'
#!/usr/bin/env bash
set -u
# invariant-clarifier managed post-push wrapper
root=$(git rev-parse --show-toplevel 2> /dev/null) || exit 0
exec "$root/scripts/git-hooks/post-push" "$@"
EOF
    chmod +x "$hook"
}

install_hooks() {
    if git config --get core.hooksPath > /dev/null 2>&1; then
        # pre-commit rejects a configured path; empty override installs local wrappers.
        env \
            GIT_CONFIG_COUNT=1 \
            GIT_CONFIG_KEY_0=core.hooksPath \
            GIT_CONFIG_VALUE_0='' \
            uv run --locked pre-commit install
    else
        run pre-commit install
    fi
    install_post_push_hook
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

render_srs_figures() (
    local source name output staging='' temporary browser
    for source in figures/figure-{1..4}.mmd figures/figure-5.puml; do
        name=${source##*/}
        name=${name%.*}.pdf
        output="build/figures/$name"
        if [[ -f "$source" && -s "$output" && ! "$source" -nt "$output" &&
            ! ../../scripts/project.sh -nt "$output" ]]; then
            continue
        fi
        if [[ -z "$staging" ]]; then
            mkdir -p build/figures
            staging=$(mktemp -d build/.srs-figures.XXXXXX)
            trap 'rm -rf -- "$staging"' EXIT
        fi
        temporary="$staging/$name"

        case "$source" in
            *.mmd)
                if [[ ! -v PUPPETEER_EXECUTABLE_PATH ]] &&
                    browser=$(command -v google-chrome-stable || command -v chromium); then
                    export PUPPETEER_EXECUTABLE_PATH="$browser"
                fi
                mmdc -i "$source" -o "$temporary" -f
                ;;
            *.puml)
                PLANTUML_SECURITY_PROFILE=SANDBOX plantuml -charset UTF-8 -tsvg -pipe < "$source" |
                    rsvg-convert -b white -f pdf -o "$temporary"
                ;;
        esac
        if [[ ! -s "$temporary" ]]; then
            echo "Missing or empty SRS figure: $name" >&2
            return 1
        fi
        mv -- "$temporary" "$output"
    done
)

build_latexmk() (
    local document="$1" directory="$1" job=main
    shift
    case "$document" in
        ppp) job=$ppp_job ;;
        epp) job=$epp_job ;;
        plan) directory=plan; job=$plan_job ;;
        srs) directory=tz; job=$srs_job ;;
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
    cd "docs/$directory"
    if [[ "$document" == srs ]]; then
        render_srs_figures
    fi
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
    build_latexmk plan -g -Werror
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
    elif [[ "$tex_root" -ef "docs/tz/$srs_job.tex" ]]; then
        build_latexmk srs
    elif [[ "$tex_root" -ef "docs/plan/$plan_job.tex" ]]; then
        build_latexmk plan
    else
        echo "Unsupported LaTeX root: $tex_root." >&2
        echo "Open docs/ppp/$ppp_job.tex, docs/epp/$epp_job.tex, docs/presentation/main.tex,"
        echo "docs/tz/$srs_job.tex, or docs/plan/$plan_job.tex." >&2
        return 1
    fi
}
sync_gitlab() {
    local remote=${GITLAB_REMOTE:-gitlab} branch=${GITLAB_BRANCH:-}
    if [[ -z "$branch" ]]; then
        branch=$(git branch --show-current)
    fi
    if [[ -z "$branch" ]]; then
        echo 'GitLab sync skipped: detached HEAD.' >&2
        return 0
    fi
    if ! git remote get-url "$remote" > /dev/null 2>&1; then
        echo "GitLab sync skipped: remote '$remote' is not configured."
        return 0
    fi
    if ! git push "$remote" "$branch:$branch"; then
        echo "GitLab sync failed for '$remote/$branch'; the main push is unaffected." >&2
    fi
    return 0
}


doctor() {
    for program in git uv bash make code xelatex latexmk biber mmdc plantuml rsvg-convert; do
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
    ppp|epp|srs|plan) build_latexmk "$1" ;;
    docs-check) docs_check ;;
    sync-gitlab) sync_gitlab ;;
    editor-document) editor_document ;;
    doctor) doctor ;;
    help)
        echo '       check-local check audit presentation ppp epp srs plan sync-gitlab docs-check zotero-sync doctor'
        echo 'Usage: make <task> OR bash scripts/project.sh <task>'
        ;;
    *) echo "Unknown task: $1" >&2; exit 2 ;;
esac
