#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

command -v openspec > /dev/null 2>&1 || {
    echo 'OpenSpec CLI is required for specification validation.' >&2
    exit 1
}
command -v reqstool > /dev/null 2>&1 || {
    echo 'reqstool CLI is required for specification validation.' >&2
    exit 1
}

if [[ "$(reqstool -V | head -n1)" != '1.1.0' ]]; then
    echo 'Specification validation requires reqstool 1.1.0.' >&2
    exit 1
fi

openspec validate --all --strict --no-interactive
# Non-strict validation keeps planned manual SVCs valid before real MVRs exist.
# Full completeness is a separate post-implementation gate.
reqstool validate local -p docs/reqstool
reqstool validate local -p docs/reqstool/core
