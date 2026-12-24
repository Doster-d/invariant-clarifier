#!/usr/bin/env bash
# Harbor 0.30.0 Compose network-boundary probe. This is not a live experiment.
set -euo pipefail

cd -- "$(dirname -- "$0")/.."
root=$PWD
bundle=/home/doster/SWECLAR-053-KT04
protected=/home/doster/SWECLAR-053-KT04-protected
compose=$protected/harbor-compose/docker-compose.yaml
base=$protected/harbor-compose-runs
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

cleanup() {
    if [[ -s "$out/new-containers.txt" ]]; then
        xargs -r docker rm --force < "$out/new-containers.txt" > "$out/cleanup.log" 2>&1 || true
    fi
}
trap cleanup EXIT

if [[ ! -f "$compose" ]]; then
    printf 'missing protected Compose overlay: %s\n' "$compose" >&2
    exit 1
fi

run_logged "$out/project.log" uv run --locked python -m scripts.experiment_task project "$bundle" agent "$stage"
agent_paths=$'d environment\nd environment/workspace\nf environment/Dockerfile\nf environment/workspace/cli.py\nf environment/workspace/example.json\nf environment/workspace/levels.py\nf instruction.md'
if [[ $(find "$stage" -mindepth 1 -printf '%y %P\n' | LC_ALL=C sort) != "$agent_paths" ]]; then
    printf 'unexpected agent projection\n' >&2
    exit 1
fi
cat > "$out/base-compose.yaml" <<'YAML'
services:
  main:
    image: debian:bookworm-slim
YAML
run_logged "$out/compose-config.log" docker compose \
    -f "$out/base-compose.yaml" -f "$compose" config
docker compose -f "$out/base-compose.yaml" -f "$compose" config --format json \
    | jq -e '.services.main.network_mode == "none"' > /dev/null
mkdir -p -- "$stage/tests/reference"
cp -- "$bundle/harbor/task.toml" "$stage/task.toml"
cp -- "$bundle/harbor/tests/Dockerfile" "$bundle/harbor/tests/test.sh" "$stage/tests/"
cp -- "$bundle/harbor/tests/reference/canary.txt" "$stage/tests/reference/"
find "$stage" -type f -printf '%P\n' | LC_ALL=C sort > "$out/stage-files.txt"

before=$out/before-containers.txt
after=$out/after-containers.txt
new=$out/new-containers.txt
docker ps -aq | LC_ALL=C sort > "$before"
python=$(uv python find 3.12.12)
cache=$(uv cache dir)
clean=(env -i "HOME=$home" "PATH=$PATH" "UV_CACHE_DIR=$cache" "PYTHONPATH=$root/scripts")
runtime=(uvx --python "$python" --isolated --no-config --no-env-file --from 'harbor==0.30.0')
cd -- "$out"
trial=kt04-sweclar-compose-${out##*.}
run_logged "$out/native.log" "${clean[@]}" "${runtime[@]}" harbor trials start \
    --path "$stage" --trial-name "$trial" --trials-dir "$out/trials" \
    --env docker --no-delete --extra-docker-compose "$compose" \
    --environment-kwarg auto_mounting=false --cpus limit --memory limit \
    --agent kt04_harbor_agent:PreparationAgent

if grep -q 'not propagated to separate verifier environments' "$out/native.log"; then
    printf 'Harbor Compose overlay is agent-only; separate verifier isolation remains unresolved\n' >&2
    exit 2
fi

docker ps -aq | LC_ALL=C sort > "$after"
comm -13 "$before" "$after" > "$new"
if [[ ! -s "$new" ]]; then
    printf 'Harbor did not leave inspectable containers\n' >&2
    exit 1
fi
mapfile -t container_ids < "$new"
docker inspect "${container_ids[@]}" > "$out/docker-inspect.json"
jq -e 'all(.[]; .HostConfig.NetworkMode == "none")' \
    "$out/docker-inspect.json" > /dev/null
jq -e 'all(.[]; ([.Mounts[]?.Source] | all(test("/var/run/docker.sock|/run/docker.sock|/home/doster|/data/source") | not)))' \
    "$out/docker-inspect.json" > /dev/null
results=$out/trials/$trial
jq -e '.exception_info == null and .verifier_result.rewards.reward == 1' \
    "$results/result.json" > /dev/null
manifest=$results/artifacts/manifest.json
if [[ ! -f "$manifest" ]]; then
    printf 'missing Harbor artifact manifest\n' >&2
    exit 1
fi
if jq -e 'any(.[]; .source == "/logs/artifacts")' "$manifest" > /dev/null; then
    printf 'Compose network boundary passed, but Harbor artifact allowlist is unresolved: /logs/artifacts is transferred automatically\n' >&2
    exit 2
fi
printf 'Harbor Compose network-boundary probe reward=1\n'
printf 'All inspectable trial containers used NetworkMode=none.\n'
printf 'This output is not a live LLM session and not a scientific result.\n'
