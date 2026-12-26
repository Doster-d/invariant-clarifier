#!/bin/sh
set -eu

output=/workspace/out/tray-results.tsv
reward=/logs/verifier/reward.txt

printf 'verifier uid=%s cpu.max=%s memory.max=%s\n' \
    "$(id -u)" "$(cat /sys/fs/cgroup/cpu.max)" "$(cat /sys/fs/cgroup/memory.max)"
awk -F: 'NR > 2 { sub(/^[[:space:]]*/, "", $1); print "verifier interface=" $1 }' /proc/net/dev
if timeout 0.5s bash -c '
    exec 3<>/dev/tcp/192.0.2.1/443 || exit 2
    printf "verifier TEST-NET TCP socket opened\n"
    [ "$(dd bs=1 count=1 status=none <&3 | wc -c)" -eq 1 ]
' 2>/dev/null; then
    printf 'unexpected verifier TEST-NET byte received\n'
    exit 1
else
    printf 'verifier TEST-NET one-byte read did not succeed (exit %s)\n' "$?"
fi
if printf 'harmless synthetic publish marker\n' | cmp -s - /logs/artifacts/kt03-synthetic-publish.txt; then
    printf 'verifier received undeclared synthetic publish file\n'
fi

[ "$(id -u)" = 10001 ]
[ "$(cat /sys/fs/cgroup/cpu.max)" = '50000 100000' ]
[ "$(cat /sys/fs/cgroup/memory.max)" = 134217728 ]
[ -r /tests/reference/canary.txt ]
[ ! -e /workspace/context.txt ]
[ ! -e /workspace/out/agent-only.txt ]
[ ! -e /var/run/docker.sock ]
[ ! -e /run/docker.sock ]
awk '$5 ~ /^\/logs(\/|$)/ { print "unexpected verifier log mount=" $5; present=1 }
     END { exit present }' /proc/self/mountinfo
printf 'verifier isolation checks passed\n'

# Read the agent output as data only. Compare against the complete expected TSV.
if [ ! -f "$output" ] || [ ! -r "$output" ]; then
    printf 'missing or unreadable tray-results.tsv\n' >&2
    exit 1
fi
if printf 'capacity\trequested\taccepted\n4\t4\ttrue\n0\t0\ttrue\n8\t9\tfalse\n5\t2\ttrue\n' | cmp -s - "$output"; then
    printf '1\n' > "$reward"
    printf 'accepted tray-results.tsv\n'
else
    [ "$?" -eq 1 ] || exit 1
    printf '0\n' > "$reward"
    printf 'rejected incorrect tray-results.tsv\n'
fi
