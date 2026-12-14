#!/usr/bin/env bash
# Scan the full git history for secrets with gitleaks. Usage: scripts/secrets-scan.sh
# Exits non-zero when a secret is found, when gitleaks fails, or when no commit was scanned:
# gitleaks itself reports success when it can't read the history.
set -euo pipefail

repo="$(git rev-parse --show-toplevel)"
# In a git worktree, .git is a file that names a folder in the main checkout by its absolute
# path. Both are mounted at their own paths, so that the name is right in the container too.
git_dir="$(git rev-parse --path-format=absolute --git-common-dir)"

code=0
output="$(docker run --rm -v "$repo:$repo:ro" -v "$git_dir:$git_dir:ro" \
  ghcr.io/gitleaks/gitleaks:latest git "$repo" --redact --no-banner --no-color 2>&1)" || code=$?
printf '%s\n' "$output"
[[ "$code" == 0 ]] || exit "$code"

if ! grep -Eq '(^|[^0-9])[1-9][0-9]* commits scanned' <<<"$output"; then
  echo "✗ No commits were scanned, so nothing was checked for secrets." >&2
  exit 1
fi
