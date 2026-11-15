# Development

Install the locked environment with `uv sync --locked`.
Run the packaging smoke test with `uv run --locked pytest`.

Update dependencies through uv and commit pyproject.toml and uv.lock together.

Run `uv run --locked ruff check .`, `uv run --locked ruff format --check .`,
`uv run --locked flake8 src tests`, and `uv run --locked ty check`.
Fix violations without weakening the WPS rule set.

Use `make install` to install dependencies and the pre-commit and pre-push hooks.
Run `make check-local` before completing changes and `make audit` for dependency vulnerabilities.
`make format` applies safe formatting fixes; never weaken lint rules to make checks pass.

## Commit messages

Use Conventional Commits 1.0.0, for example `feat(api): add validation`.
The commit-msg hook validates the message. Aggregate checks validate repository history.
Reinstall hooks with `make hooks` after changing hook configuration.
