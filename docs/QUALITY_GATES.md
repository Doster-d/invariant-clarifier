# Quality gates

Ruff checks Python style, imports, security rules, and formatting.
Flake8 runs the full WPS rule set without WPS exclusions.
ty checks application and test types and treats warnings as errors.

deptry checks application dependency usage; dynamic imports may need configuration.
Vulture detects unused code with confidence of at least 80 percent.
rumdl validates Markdown, ShellCheck validates Bash, and check-jsonschema validates configuration.
A local schema describes VS Code extension recommendations.

detect-secrets scans text files for potential credentials.
pip-audit checks resolved application and development dependencies for known vulnerabilities.
Export pinned requirements from uv.lock before auditing them. The audit requires network access.

The pre-commit hook checks changed files. The pre-push hook runs `make check-local`.
File hygiene checks validate syntax, conflict markers, trailing spaces, and LF line endings.
Use `make check` to run local checks and the dependency audit together.

Commitizen validates Conventional Commits in the commit-msg hook and aggregate history checks.
Normal Git merge and fixup messages use Commitizen default exceptions.
