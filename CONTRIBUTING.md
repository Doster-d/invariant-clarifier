# Development

Install the locked environment with `uv sync --locked`.
Run the packaging smoke test with `uv run --locked pytest`.

Update dependencies through uv and commit pyproject.toml and uv.lock together.

Run `uv run --locked ruff check .`, `uv run --locked ruff format --check .`,
`uv run --locked flake8 src tests`, and `uv run --locked ty check`.
Fix violations without weakening the WPS rule set.
