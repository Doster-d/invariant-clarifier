"""Harbor preparation probe for the protected SWE-Clar 053 bundle.

This agent checks the projected environment and writes a deterministic structured
artifact. It is not a live LLM session and is not an experimental result.
"""

from typing import override

from harbor.agents.nop import NopAgent

_AUDIT = r"""
set -eu
printf 'uid=%s cpu.max=%s memory.max=%s pids.max=%s\n' \
    "$(id -u)" "$(cat /sys/fs/cgroup/cpu.max)" \
    "$(cat /sys/fs/cgroup/memory.max)" "$(cat /sys/fs/cgroup/pids.max)"
if timeout 0.5s bash -c '
    exec 3<>/dev/tcp/192.0.2.1/443 || exit 2
    [ "$(dd bs=1 count=1 status=none <&3 | wc -c)" -eq 1 ]
' 2>/dev/null; then
    printf 'unexpected network byte received\n'
    exit 1
else
    printf 'network one-byte read did not succeed (exit %s)\n' "$?"
fi
[ "$(id -u)" = 10001 ]
for absent in /tests /workspace/tests /workspace/.git /workspace/.env \
    /workspace/source /workspace/participant /run/docker.sock /var/run/docker.sock; do
    if [ -e "$absent" ]; then
        printf 'unexpected agent-visible path: %s\n' "$absent"
        exit 1
    fi
done
[ "$(python -c 'import pathlib; print(pathlib.Path(
    "/workspace/levels.py"
).is_file())')" = True ]
python - <<'PY'
import json
from pathlib import Path
payload = {
    'task_id': 'SWECLAR-053',
    'property': {'property_id': 'harbor-preparation-probe'},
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
printf 'preparation Harbor probe completed\n'
"""


class PreparationAuditError(RuntimeError):
    """The projected Harbor workspace failed its preparation audit."""


class PreparationAgent(NopAgent):
    """Run only the public projection audit in the Harbor agent container."""

    @staticmethod  # noqa: WPS602
    @override
    def name() -> str:  # noqa: WPS602
        """Return the name recorded by Harbor."""
        return 'kt04-sweclar-preparation'

    @override
    async def run(self, instruction, environment, context) -> None:
        """Audit the projected workspace and create a non-experimental artifact."""
        execution = await environment.exec(_AUDIT)
        self.logs_dir.joinpath('sandbox.txt').write_text(
            '\n'.join(filter(None, (execution.stdout, execution.stderr))),
            encoding='utf-8',
        )
        if execution.return_code != 0:
            raise PreparationAuditError(execution.return_code)
