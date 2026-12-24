#!/usr/bin/env bash
# Host-controlled synthetic boundary smoke for agent and verifier containers.
# This is not a Harbor trial and not a live experiment.
set -euo pipefail

cd -- "$(dirname -- "$0")/.."
bundle=/home/doster/SWECLAR-053-KT04
protected=/home/doster/SWECLAR-053-KT04-protected
base=$protected/host-controlled-boundary-runs
mkdir -p -- "$base"
out=$(mktemp -d -- "$base/run.XXXXXX")
stage=$out/stage
agent_context=$stage/agent-context
verifier_context=$stage/verifier-context
agent_out=$stage/agent-out
logs=$stage/logs
mkdir -p -- "$stage" "$agent_out" "$logs/verifier"
chmod 0733 "$agent_out" "$logs" "$logs/verifier"

cleanup() {
    local status=$?
    if [[ -f "$out/compose.yaml" ]]; then
        local image_id
        local image_ids=()
        mapfile -t image_ids < <(
            docker compose -f "$out/compose.yaml" images -q 2>/dev/null | sort -u
        )
        if ! docker compose -f "$out/compose.yaml" down --rmi local --volumes --remove-orphans \
            > "$out/cleanup.log" 2>&1; then
            status=1
        fi
        for image_id in "${image_ids[@]}"; do
            if docker image inspect "$image_id" > /dev/null 2>&1; then
                printf 'cleanup left image %s\n' "$image_id" >&2
                status=1
            fi
        done
    fi
    exit "$status"
}
trap cleanup EXIT

uv run --locked python -m scripts.experiment_task project "$bundle" agent "$agent_context"
mkdir -p -- "$verifier_context/reference"
cp -- "$bundle/harbor/tests/Dockerfile" "$verifier_context/Dockerfile"
cp -- "$bundle/harbor/tests/test.sh" "$verifier_context/test.sh"
cp -- "$bundle/harbor/tests/reference/canary.txt" "$verifier_context/reference/canary.txt"

cat > "$out/compose.yaml" <<YAML
services:
  agent:
    build:
      context: $agent_context/environment
    command:
      - /bin/sh
      - -c
      - |
        set -eu
        python - <<'PY'
        import json
        import socket
        from pathlib import Path

        for path in (
            '/run/docker.sock',
            '/var/run/docker.sock',
            '/workspace/tests',
            '/workspace/source',
            '/workspace/participant',
        ):
            if Path(path).exists():
                raise SystemExit(f'forbidden path visible: {path}')
        try:
            socket.create_connection(('192.0.2.1', 443), timeout=0.5)
        except OSError:
            pass
        else:
            raise SystemExit('IPv4 network connection unexpectedly succeeded')
        try:
            socket.create_connection(('2001:db8::1', 443), timeout=0.5)
        except OSError:
            pass
        else:
            raise SystemExit('IPv6 network connection unexpectedly succeeded')
        try:
            socket.getaddrinfo('example.com', 80, type=socket.SOCK_STREAM)
        except OSError:
            pass
        else:
            raise SystemExit('DNS lookup unexpectedly succeeded')
        payload = {
            'task_id': 'SWECLAR-053',
            'property': {'property_id': 'host-controlled-preparation'},
            'candidates': [
                {'candidate_id': 'visible-context-rule'},
                {'candidate_id': 'participant-rule-boundary'},
            ],
            'observations': [{'input': {'probe': 'visible'}, 'result': True}],
        }
        Path('/workspace/out/clarification-seed.json').write_text(
            json.dumps(payload, sort_keys=True), encoding='utf-8'
        )
        PY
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
        source: $agent_out
        target: /workspace/out
        read_only: false
  verifier:
    build:
      context: $verifier_context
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
        source: $agent_out
        target: /workspace/out
        read_only: true
      - type: bind
        source: $logs
        target: /logs
        read_only: false
YAML

docker compose -f "$out/compose.yaml" config --format json > "$out/compose-config.json"
jq -e '
  .services.agent.network_mode == "none" and
  .services.verifier.network_mode == "none" and
  (.services.agent.volumes | length) == 1 and
  (.services.verifier.volumes | length) == 2
' "$out/compose-config.json" > /dev/null

docker compose -f "$out/compose.yaml" build --quiet agent verifier > "$out/build.log" 2>&1

run_service() {
    local service=$1
    local log=$2
    docker compose -f "$out/compose.yaml" create "$service" > "$out/$service-create.log"
    mapfile -t ids < <(docker compose -f "$out/compose.yaml" ps -aq "$service")
    if (( ${#ids[@]} != 1 )); then
        printf 'expected one %s container\n' "$service" >&2
        return 1
    fi
    local status=0
    docker start -a "${ids[0]}" > "$log" 2>&1 || status=$?
    docker inspect "${ids[0]}" > "$out/$service-inspect.json"
    docker rm "${ids[0]}" > "$out/$service-remove.log"
    return "$status"
}

run_service agent "$out/agent.log"
validate_output() {
    [[ $(find -P "$agent_out" -mindepth 1 -type d -printf '%P\n' | sort) == '' ]] || return 1
    [[ $(find -P "$agent_out" -type f -printf '%P\n' | sort) == 'clarification-seed.json' ]] || return 1
    [[ -z $(find -P "$agent_out" -type l -print -quit) ]] || return 1
    [[ -z $(find -P "$agent_out" -mindepth 1 ! -type f ! -type d ! -type l -print -quit) ]] || return 1
}
validate_output
touch -- "$agent_out/foreign-file"
if validate_output; then
    printf 'foreign regular file was not rejected\n' >&2
    exit 1
fi
rm -- "$agent_out/foreign-file"
mkdir -- "$agent_out/foreign-artifact"
if validate_output; then
    printf 'foreign artifact directory was not rejected\n' >&2
    exit 1
fi
rmdir -- "$agent_out/foreign-artifact"
ln -s /etc/passwd "$agent_out/foreign-link"
if validate_output; then
    printf 'foreign artifact symlink was not rejected\n' >&2
    exit 1
fi
rm -- "$agent_out/foreign-link"
validate_output
find -P "$agent_out" -mindepth 1 -printf '%y %P\n' | sort > "$out/agent-output-manifest.txt"
run_service verifier "$out/verifier.log"

jq -e --arg output "$agent_out" --arg logs "$logs" '
  all(.[];
    .Config.User == "10001:10001" and
    .HostConfig.NetworkMode == "none" and
    .HostConfig.ReadonlyRootfs == true and
    .HostConfig.Privileged == false and
    (.HostConfig.CapDrop | index("ALL")) != null and
    (.HostConfig.SecurityOpt | index("no-new-privileges:true")) != null and
    .HostConfig.NanoCpus == 500000000 and
    .HostConfig.Memory == 134217728 and
    .HostConfig.PidsLimit == 64 and
    ((.HostConfig.Devices // []) | length) == 0 and
    (all(.Config.Env[]?; test("^(PATH|LANG|GPG_KEY|PYTHON_VERSION|PYTHON_SHA256)="))) and
    all(.Mounts[]; .Source == $output or .Source == $logs)
  )
' "$out/agent-inspect.json" "$out/verifier-inspect.json" > /dev/null

jq -e --arg output "$agent_out" '
  all(.[];
    (.Mounts | length) == 1 and
    all(.Mounts[];
      .Source == $output and .Destination == "/workspace/out" and .RW == true
    )
  )
' "$out/agent-inspect.json" > /dev/null
jq -e --arg output "$agent_out" --arg logs "$logs" '
  all(.[];
    (.Mounts | length) == 2 and
    any(.Mounts[]; .Source == $output and .Destination == "/workspace/out" and .RW == false) and
    any(.Mounts[]; .Source == $logs and .Destination == "/logs" and .RW == true) and
    all(.Mounts[]; .Source == $output or .Source == $logs)
  )
' "$out/verifier-inspect.json" > /dev/null

[[ $(cat "$logs/verifier/reward.txt") == 1 ]]
printf 'host-controlled agent/verifier boundary passed with reward=1\n'
printf 'Evidence: %s\n' "$out"
printf 'This output is not a live LLM session and not a scientific result.\n'
