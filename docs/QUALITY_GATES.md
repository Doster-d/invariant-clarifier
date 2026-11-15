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
