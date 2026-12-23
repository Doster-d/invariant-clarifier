"""Deterministic host-side adapter for the public KT-03 Harbor smoke."""

import os
import shlex
from typing import override

from harbor.agents.nop import NopAgent

_AUDIT = r"""
set -eu
printf 'agent uid=%s cpu.max=%s memory.max=%s\n' \
    "$(id -u)" "$(cat /sys/fs/cgroup/cpu.max)" "$(cat /sys/fs/cgroup/memory.max)"
awk -F: 'NR > 2 {
    sub(/^[[:space:]]*/, "", $1); print "agent interface=" $1
}' /proc/net/dev
if timeout 0.5s bash -c '
    exec 3<>/dev/tcp/192.0.2.1/443 || exit 2
    printf "agent TEST-NET TCP socket opened\n"
    [ "$(dd bs=1 count=1 status=none <&3 | wc -c)" -eq 1 ]
' 2>/dev/null; then
    printf 'unexpected agent TEST-NET byte received\n'
    exit 1
else
    printf 'agent TEST-NET one-byte read did not succeed (exit %s)\n' "$?"
fi
[ "$(id -u)" = 10001 ]
[ "$(cat /sys/fs/cgroup/cpu.max)" = '50000 100000' ]
[ "$(cat /sys/fs/cgroup/memory.max)" = 134217728 ]
[ "$(cat /workspace/context.txt)" = 'Synthetic input context.' ]
for absent in /tests /workspace/tests /tests/reference/canary.txt /run/docker.sock \
    /var/run/docker.sock /run/host /workspace/.git /workspace/.env \
    /source /participant /workspace/source /workspace/participant; do
    if [ -e "$absent" ]; then
        printf 'unexpected agent-visible path: %s\n' "$absent"
        exit 1
    fi
done
if [ -w /logs/verifier ]; then
    printf 'agent has a writable local /logs/verifier directory\n'
fi
awk '$5 ~ /^\/logs(\/|$)/ { print "unexpected agent log mount=" $5; present=1 }
     END { exit present }' /proc/self/mountinfo
[ ! -e "$2" ]
printf 'agent isolation checks passed\n'

case "$1" in
    timeout) exit 0 ;;
    reject) exact_fit=false ;;
    accept|publish) exact_fit=true ;;
    *) exit 2 ;;
esac

{
    printf 'capacity\trequested\taccepted\n'
    printf '%s\t%s\t%s\n' 4 4 "$exact_fit" 0 0 true 8 9 false 5 2 true
} > /workspace/out/tray-results.tsv
printf 'not declared\n' > /workspace/out/agent-only.txt
if [ "$1" = publish ]; then
    printf 'harmless synthetic publish marker\n' \
        > /logs/artifacts/kt03-synthetic-publish.txt
fi
"""


class SyntheticAgent(NopAgent):
    """Use native agent exec as the task's configured unprivileged user."""

    @staticmethod
    @override
    def name() -> str:  # noqa: WPS602 - Harbor's agent interface requires a static name.
        """Return the synthetic agent name recorded by Harbor."""
        return 'kt03-synthetic'

    @override
    async def run(self, instruction, environment, context) -> None:
        """Probe isolation and emit only this synthetic case's fixture data."""
        case = os.environ['KT03_HARBOR_CASE']
        sentinel = shlex.quote(os.environ['KT03_HARBOR_HOST_SENTINEL'])
        command = f'set -- {shlex.quote(case)} {sentinel}\n{_AUDIT}'
        execution = await environment.exec(command)
        self.logs_dir.joinpath('sandbox.txt').write_text(
            '\n'.join(filter(None, (execution.stdout, execution.stderr))),
            encoding='utf-8',
        )
        if execution.return_code != 0:
            message = f'Synthetic agent audit exited {execution.return_code}'
            raise RuntimeError(message)
        if case == 'timeout':
            await environment.exec(
                r"""set -eu
                    printf 'synthetic sleep started\n' > /logs/agent/timeout-started.txt
                    exec sleep 8"""
            )
