#!/usr/bin/env bash
# Harbor preparation probe for SWECLAR-053. This is not a live D experiment.
set -euo pipefail

cd -- "$(dirname -- "$0")/.."
root=$PWD
bundle=/home/doster/SWECLAR-053-KT04
base=/home/doster/SWECLAR-053-KT04-protected/harbor-runs
mkdir -p -- "$base"
out=$(mktemp -d -- "$base/run.XXXXXX")
stage=$out/stage
home=$out/home
mkdir -p -- "$home"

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

run_logged "$out/project.log" uv run --locked python -m scripts.experiment_task project "$bundle" agent "$stage"
agent_paths=$'d environment\nd environment/workspace\nf environment/Dockerfile\nf environment/workspace/cli.py\nf environment/workspace/example.json\nf environment/workspace/levels.py\nf instruction.md'
if [[ $(find "$stage" -mindepth 1 -printf '%y %P\n' | LC_ALL=C sort) != "$agent_paths" ]]; then
    printf 'unexpected agent projection\n' >&2
    exit 1
fi
mkdir -p -- "$stage/tests/reference"
cp -- "$bundle/harbor/task.toml" "$stage/task.toml"
cp -- "$bundle/harbor/tests/Dockerfile" "$bundle/harbor/tests/test.sh" "$stage/tests/"
cp -- "$bundle/harbor/tests/reference/canary.txt" "$stage/tests/reference/"
find "$stage" -type f -printf '%P\n' | LC_ALL=C sort > "$out/stage-files.txt"

python=$(uv python find 3.12.12)
cache=$(uv cache dir)
clean=(env -i "HOME=$home" "PATH=$PATH" "UV_CACHE_DIR=$cache" "PYTHONPATH=$root/scripts")
runtime=(uvx --python "$python" --isolated --no-config --no-env-file --from 'harbor==0.30.0')
cd -- "$out"
run_logged "$out/version.log" "${clean[@]}" "${runtime[@]}" harbor --version
run_logged "$out/docker.log" "${clean[@]}" docker info --format 'server={{.ServerVersion}} cgroup={{.CgroupVersion}} arch={{.Architecture}}'
run_logged "$out/compose.log" "${clean[@]}" docker compose version
trial=kt04-sweclar-${out##*.}
run_logged "$out/native.log" "${clean[@]}" "${runtime[@]}" harbor trials start \
    --path "$stage" --trial-name "$trial" --trials-dir "$out/trials" \
    --env docker --environment-kwarg auto_mounting=false --cpus limit --memory limit \
    --agent kt04_harbor_agent:PreparationAgent
results=$out/trials/$trial
jq -e '.exception_info == null and .verifier_result.rewards.reward == 1' \
    "$results/result.json" > /dev/null
printf 'Harbor preparation probe reward=1\n'
printf 'This output is not a live LLM session and not a scientific result.\n'
