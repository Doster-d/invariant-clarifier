#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

command -v reqstool > /dev/null 2>&1 || {
    echo 'reqstool CLI is required for completeness validation.' >&2
    exit 1
}

if [[ "$(reqstool -V | head -n1)" != '1.1.0' ]]; then
    echo 'Reqstool completeness validation requires reqstool 1.1.0.' >&2
    exit 1
fi

reqstool status --check-all-reqs-met local -p docs/reqstool
reqstool status --check-all-reqs-met local -p docs/reqstool/core
