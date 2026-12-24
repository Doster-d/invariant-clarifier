#!/usr/bin/env bash
# Host-controlled verifier staging for a Harbor agent artifact.
# This is a synthetic boundary check, not a live experiment.
set -euo pipefail

trial_root=${1:?usage: $0 HARBOR_TRIAL_ROOT}
protected=${IC_PROTECTED_ROOT:-/home/doster/SWECLAR-053-KT04-protected}
bundle=/home/doster/SWECLAR-053-KT04
harbor_runs=$protected/harbor-compose-runs
if [[ "$trial_root" != /* ]]; then
    printf 'trial root must be an absolute path\n' >&2
    exit 1
fi
reject_symlink_components() {
    local path=$1
    while [[ "$path" != / ]]; do
        if [[ -L "$path" ]]; then
            printf 'trial path contains a symlink component: %s\n' "$path" >&2
            exit 1
        fi
        path=$(dirname -- "$path")
    done
}
reject_symlink_components "$harbor_runs"
reject_symlink_components "$trial_root"
harbor_runs_real=$(realpath -e -- "$harbor_runs")
trial_real=$(realpath -e -- "$trial_root")
case "$trial_real" in
    "$harbor_runs_real"/run.*/trials/*) ;;
    *)
        printf 'trial root is outside the protected Harbor runs directory\n' >&2
        exit 1
        ;;
esac
base=$protected/compose-verifier-runs
mkdir -p -- "$base"
out=$(mktemp -d -- "$base/run.XXXXXX")
stage=$out/stage
context=$out/verifier-context
logs=$out/logs
mkdir -p -- "$stage/out" "$context/reference" "$logs/verifier"
chmod 0777 "$logs" "$logs/verifier"

cleanup() {
    if [[ -f "$out/compose.yaml" ]]; then
        docker compose -f "$out/compose.yaml" down --volumes --remove-orphans \
            > "$out/cleanup.log" 2>&1 || true
    fi
}
trap cleanup EXIT

manifest=$trial_real/artifacts/manifest.json
seed=$trial_real/artifacts/workspace/out/clarification-seed.json
for path in \
    "$trial_real" \
    "$trial_real/artifacts" \
    "$trial_real/artifacts/workspace" \
    "$trial_real/artifacts/workspace/out" \
    "$manifest" \
    "$seed"
do
    if [[ -L "$path" ]]; then
        printf 'Harbor trial path contains a symlink: %s\n' "$path" >&2
        exit 1
    fi
done
if [[ ! -d "$trial_real/artifacts" || ! -d "$trial_real/artifacts/workspace/out" ]]; then
    printf 'missing Harbor artifact directories\n' >&2
    exit 1
fi
if [[ ! -f "$manifest" || ! -f "$seed" ]]; then
    printf 'missing Harbor artifact input\n' >&2
    exit 1
fi
jq -e 'any(.[]; .source == "/workspace/out/clarification-seed.json" and .destination == "artifacts/workspace/out/clarification-seed.json" and .type == "file")' "$manifest" > /dev/null
source_digest=$(sha256sum "$seed" | cut -d' ' -f1)
python3 - "$seed" "$stage/out/clarification-seed.json" "$source_digest" <<'PY'
import hashlib
import os
import stat
import sys

source, destination, expected = sys.argv[1:]
source_fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW)
try:
    source_stat = os.fstat(source_fd)
    if not stat.S_ISREG(source_stat.st_mode) or source_stat.st_uid != os.getuid():
        raise SystemExit('source is not an owner regular file')
    destination_fd = os.open(
        destination,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
        0o600,
    )
    try:
        digest = hashlib.sha256()
        with os.fdopen(source_fd, 'rb', closefd=False) as source_stream, os.fdopen(
            destination_fd,
            'wb',
            closefd=False,
        ) as destination_stream:
            while chunk := source_stream.read(1024 * 1024):
                digest.update(chunk)
                destination_stream.write(chunk)
            destination_stream.flush()
        if digest.hexdigest() != expected:
            raise SystemExit('source changed during host staging')
    finally:
        os.close(destination_fd)
finally:
    os.close(source_fd)
    os.chmod(destination, 0o644)
PY
expected='out/clarification-seed.json'
validate_stage() {
    [[ $(find -P "$stage" -mindepth 1 -type d -printf '%P\n' | sort) == 'out' ]] || return 1
    [[ $(find -P "$stage" -type f -printf '%P\n' | sort) == "$expected" ]] || return 1
    [[ -z $(find -P "$stage" -type l -print -quit) ]] || return 1
}
validate_stage
if jq -e 'any(.[]; .source == "/logs/artifacts")' "$manifest" > /dev/null; then
    printf 'Harbor native /logs/artifacts transfer remains unresolved\n' > "$out/harbor-blocker.log"
fi
touch "$stage/out/extra.txt"
if validate_stage; then
    printf 'host staging failed to reject an extra file\n' >&2
    exit 1
fi
printf 'extra-file rejected by host staging allowlist\n' > "$out/negative-tests.log"
rm -- "$stage/out/extra.txt"
ln -s /etc/passwd "$stage/out/symlink"
if validate_stage; then
    printf 'host staging failed to reject a symlink\n' >&2
    exit 1
fi
printf 'symlink rejected by host staging allowlist\n' >> "$out/negative-tests.log"
rm -- "$stage/out/symlink"
validate_stage
find -P "$stage" -type f -printf '%P\n' | sort > "$out/staged-files.txt"
cp -- "$manifest" "$out/native-artifact-manifest.json"

cp -- "$bundle/harbor/tests/Dockerfile" "$context/Dockerfile"
cp -- "$bundle/harbor/tests/test.sh" "$context/test.sh"
cp -- "$bundle/harbor/tests/reference/canary.txt" "$context/reference/canary.txt"
cat > "$out/compose.yaml" <<YAML
services:
  verifier:
    build:
      context: $context
    command: ["/bin/sh", "-c", "mkdir -p /logs/verifier && exec /tests/test.sh"]
    network_mode: none
    read_only: true
    user: "10001:10001"
    cap_drop: [ALL]
    security_opt: [no-new-privileges:true]
    pids_limit: 64
    mem_limit: 128m
    cpus: 0.5
    volumes:
      - type: bind
        source: $stage
        target: /workspace
        read_only: true
      - type: bind
        source: $logs
        target: /logs
        read_only: false
YAML

docker compose -f "$out/compose.yaml" config --format json > "$out/compose-config.json"
jq -e '
  .services.verifier.network_mode == "none" and
  .services.verifier.read_only == true and
  (.services.verifier.cap_drop | index("ALL")) != null and
  (.services.verifier.volumes | length) == 2
' "$out/compose-config.json" > /dev/null

docker compose -f "$out/compose.yaml" build --quiet verifier > "$out/build.log" 2>&1
docker compose -f "$out/compose.yaml" create verifier > "$out/create.log"
mapfile -t container_ids < <(docker compose -f "$out/compose.yaml" ps -aq verifier)
if (( ${#container_ids[@]} == 0 )); then
    printf 'host verifier container was not created\n' >&2
    exit 1
fi
container_id=${container_ids[0]}
start_status=0
docker start -a "$container_id" > "$out/verifier.log" 2>&1 || start_status=$?
docker inspect "$container_id" > "$out/docker-inspect.json"
docker cp "$container_id:/logs/verifier/reward.txt" "$out/reward.txt"
if (( start_status != 0 )); then
    exit "$start_status"
fi
jq -e --arg stage "$stage" --arg logs "$logs" '
  all(.[];
    .HostConfig.NetworkMode == "none" and
    .HostConfig.ReadonlyRootfs == true and
    .HostConfig.Privileged == false and
    (.HostConfig.CapDrop | index("ALL")) != null and
    (.HostConfig.SecurityOpt | index("no-new-privileges:true")) != null and
    .HostConfig.NanoCpus == 500000000 and
    .HostConfig.Memory == 134217728 and
    .HostConfig.PidsLimit == 64 and
    ((.HostConfig.Devices // []) | length) == 0 and
    (all(.Config.Env[]?; test("(?i)(^|_)(api_key|secret|token|password|credential|aws_[a-z_]+)(=|$)") | not)) and
    (.Mounts | length) == 2 and
    any(.Mounts[]; .Source == $stage and .Destination == "/workspace" and .RW == false) and
    any(.Mounts[]; .Source == $logs and .Destination == "/logs" and .RW == true) and
    all(.Mounts[]; .Source == $stage or .Source == $logs)
  )
' "$out/docker-inspect.json" > /dev/null
[[ $(cat "$out/reward.txt") == 1 ]]
printf 'host-staged Compose verifier passed with reward=1\n'
printf 'Evidence: %s\n' "$out"
printf 'This output is not a live LLM session and not a scientific result.\n'
