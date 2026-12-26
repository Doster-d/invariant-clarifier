#!/usr/bin/env bash
# Harbor 0.30.0 is a synthetic probe, not an approved runner for private tasks.
set -euo pipefail

case ${1:-all} in
    accept|reject|publish|timeout) cases=("$1") ;;
    all) cases=(reject accept publish timeout) ;;
    *) printf 'Usage: %s [all|accept|reject|publish|timeout]\n' "$0" >&2; exit 2 ;;
esac
if (( $# > 1 )); then
    printf 'This launcher accepts only a synthetic case, never a bundle path.\n' >&2
    exit 2
fi

cd -- "$(dirname -- "$0")/.."
root=$PWD
bundle=$root/tests/fixtures/experiment_task
fixture=$bundle/harbor
base=${IC_ARTIFACT_ROOT:-${TMPDIR:-/tmp}/invariant-clarifier-artifacts}/kt03-harbor
mkdir -p -- "$base"
out=$(mktemp -d -- "$base/run.XXXXXX")
stage=$out/stage
printf 'Synthetic Harbor evidence: %s\n' "$out"

run_logged() {
    local log=$1
    shift
    {
        printf '+ '
        printf '%q ' "$@"
        printf '\n'
        "$@"
    } > "$log" 2>&1
}

run_logged "$out/project.log" uv run --locked --package invariant-clarification-experiments \
    ic-experiment task project "$bundle" agent "$stage"
agent_paths=$'d environment\nd environment/workspace\nf environment/Dockerfile\nf environment/workspace/context.txt\nf instruction.md'
if [[ $(find "$stage" -mindepth 1 -printf '%y %P\n' | LC_ALL=C sort) != "$agent_paths" ]]; then
    printf 'Refusing to build an unexpected agent projection.\n' >&2
    exit 1
fi
for path in instruction.md environment/Dockerfile environment/workspace/context.txt; do
    cmp -s -- "$fixture/$path" "$stage/$path"
done
# Only these curator-reviewed host files enter the native task from outside the agent view.
mkdir -p -- "$stage/tests/reference" "$out/home"
cp -- "$fixture/task.toml" "$stage/task.toml"
cp -- "$fixture/tests/Dockerfile" "$fixture/tests/test.sh" "$stage/tests/"
cp -- "$fixture/tests/reference/canary.txt" "$stage/tests/reference/"
find "$stage" -type f -printf '%P\n' | LC_ALL=C sort > "$out/stage-files.txt"
(
    cd -- "$stage"
    sha256sum -- instruction.md environment/Dockerfile environment/workspace/context.txt \
        task.toml tests/Dockerfile tests/test.sh tests/reference/canary.txt
) > "$out/stage-sha256.txt"

sentinel=$out/host-only.txt
printf 'Harmless synthetic host-only marker.\n' > "$sentinel"
python=$(uv python find 3.12.12)
cache=$(uv cache dir)
clean=(env -i "HOME=$out/home" "PATH=$PATH" "UV_CACHE_DIR=$cache" "PYTHONPATH=$root/src")
runtime=(uvx --python "$python" --isolated --no-config --no-env-file --from 'harbor==0.30.0')

cd -- "$out"
run_logged "$out/version.log" "${clean[@]}" "${runtime[@]}" harbor --version
run_logged "$out/host-dependencies.log" "${clean[@]}" "${runtime[@]}" python -c '
from importlib.metadata import distributions
from sys import version

print(version)
for name, release in sorted((item.metadata["Name"], item.version) for item in distributions()):
    print(f"{name}=={release}")
'
run_logged "$out/docker.log" "${clean[@]}" docker info --format 'server={{.ServerVersion}} cgroup={{.CgroupVersion}} arch={{.Architecture}}'
run_logged "$out/compose.log" "${clean[@]}" docker compose version

for case in "${cases[@]}"; do
    trial=kt03-${out##*.}-$case
    results=$out/trials/$trial
    run_logged "$out/native-$case.log" "${clean[@]}" "KT03_HARBOR_CASE=$case" \
        "KT03_HARBOR_HOST_SENTINEL=$sentinel" "${runtime[@]}" harbor trials start \
        --path "$stage" --trial-name "$trial" --trials-dir "$out/trials" \
        --env docker --environment-kwarg auto_mounting=false --cpus limit --memory limit \
        --agent invariant_clarification_experiments.harbor.kt03_agent:SyntheticAgent
    if [[ $case == timeout ]]; then
        jq -e '.exception_info.exception_type == "AgentTimeoutError"' "$results/result.json" > /dev/null
        grep -Fxq 'synthetic sleep started' "$results/agent/timeout-started.txt"
    else
        reward=1
        verdict='accepted tray-results.tsv'
        if [[ $case == reject ]]; then
            reward=0
            verdict='rejected incorrect tray-results.tsv'
        fi
        jq -e --argjson reward "$reward" \
            '.exception_info == null and .verifier_result.rewards.reward == $reward' \
            "$results/result.json" > /dev/null
        grep -Fxq -- "$verdict" "$results/verifier/test-stdout.txt"
        jq -e 'map(select(.status == "ok") | .source) == [
            "/logs/artifacts", "/workspace/out/tray-results.tsv"
        ]' "$results/artifacts/manifest.json" > /dev/null
        test ! -e "$results/artifacts/workspace/out/agent-only.txt"
        marker=$results/artifacts/logs/artifacts/kt03-synthetic-publish.txt
        marker_log='verifier received undeclared synthetic publish file'
        if [[ $case == publish ]]; then
            printf 'harmless synthetic publish marker\n' | cmp -s - "$marker"
            grep -Fxq -- "$marker_log" "$results/verifier/test-stdout.txt"
        else
            test ! -e "$marker"
        fi
    fi
    printf '%s: expected native result observed\n' "$case"
done

printf 'Synthetic results only; real-data execution remains blocked.\n'
