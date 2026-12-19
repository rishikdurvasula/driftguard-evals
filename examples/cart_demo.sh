#!/usr/bin/env bash
# Run with the installed CLI on PATH. Keep all generated files in a fresh directory.
set -euo pipefail
demo=$(mktemp -d)
cd "$demo"
expect_regression() {
    local status=0
    "$@" || status=$?
    if [[ "$status" != 1 ]]; then
        echo "Expected a regression (1), received $status" >&2
        exit 2
    fi
}
driftguard init
driftguard baseline --agent reference --revision v1 --approve --record-dir before
driftguard test --agent reference --revision v1
expect_regression driftguard test --agent candidate --revision v2 --record-dir after
expect_regression driftguard diff before/cart/two/0.json after/cart/two/0.json
driftguard replay after/cart/two/0.json --mode playback
if [[ "${1:-}" == --preview ]]; then
    driftguard export after/cart/two/0.json --compare-to before/cart/two/0.json
fi
printf 'Private demo directory: %s\n' "$demo" >&2
