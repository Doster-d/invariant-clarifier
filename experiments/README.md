# Invariant Clarification Experiments

This package contains research-only task, live-session, and synthetic Harbor tooling.

## Install

The application package is a normal dependency of the research package:

```bash
uv sync --locked --package invariant-clarification-experiments
uv run --locked --no-dev --package invariant-clarification-experiments ic-experiment --help
```

The application distribution does not include this namespace, task data, or Harbor adapters.

## Commands

```bash
uv run --locked --no-dev --package invariant-clarification-experiments \
  ic-experiment task schemas
uv run --locked --no-dev --package invariant-clarification-experiments \
  ic-experiment task validate /path/to/bundle
uv run --locked --no-dev --package invariant-clarification-experiments \
  ic-experiment task project /path/to/bundle agent /path/to/output
uv run --locked --no-dev --package invariant-clarification-experiments \
  ic-experiment run --bundle /path/to/bundle --database /path/to/session.sqlite3 \
  --mode D --strategy D0
```

Use `--session-id` with the same database to resume a stored session. The research runner
delegates clarification state and persistence to the application live runtime.

## Synthetic Harbor smoke

Run the public synthetic probe from the repository root:

```bash
bash experiments/scripts/kt03_harbor_smoke.sh accept
```

The probe uses Harbor `0.30.0` and synthetic data only. It does not prove strict network
isolation or safe private-artifact transfer for closed tasks.
