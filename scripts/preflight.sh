#!/usr/bin/env bash
# Fast pre-push checks that otherwise only surface after a ~20-minute CI run: a second migration
# head, a stale SNAP page-token digest (#135), and lint/type errors. Run it after merging main and
# before pushing. It does not run the full test suite — that stays in CI.
#
# Usage: scripts/preflight.sh   (or: make preflight)
set -euo pipefail

git fetch -q origin main || true
behind="$(git rev-list --count HEAD..origin/main 2>/dev/null || echo 0)"
if [[ "$behind" != "0" ]]; then
  echo "⚠ $behind commit(s) on origin/main are not in this branch — merge main first; migration-head"
  echo "  and token-digest collisions only appear once main is merged in." >&2
fi

docker compose run --rm --no-deps -T api sh -c '
  set -e
  ruff check . && ruff format --check . && mypy
  heads=$(alembic heads | grep -c .)
  if [ "$heads" != "1" ]; then
    echo "✗ $heads migration heads — rebase your migration so there is a single head" >&2
    alembic heads >&2
    exit 1
  fi
  pytest tests/test_snap_vocabulary.py -q --no-cov -p no:cacheprovider
'
echo "✓ preflight passed — single migration head, token digest current, lint and types clean"
