#!/usr/bin/env bash
# The one command that says whether a change is done. CI runs this same file.
# Needs no network: every upstream is faked in the tests.
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== python tests"
python -m pytest -q

echo "== front-end syntax"
for f in static/*.js; do
  node --input-type=module --check < "$f"
done

echo "All checks passed."
