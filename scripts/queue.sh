#!/usr/bin/env bash
# The merge queue (docs/merging.md): agents in VMs see each other only on GitHub, so the queue
# is a label on the pull request, and what one waits for is said in a comment on it.
#
#   scripts/queue.sh add <pr> [<stacked-on-pr>]   ready to merge: label it and say so on it
#   scripts/queue.sh list                         the queue, oldest first, for the merge agent
#
# Only the merge agent merges (make land). Adding a pull request to the queue merges nothing.
set -euo pipefail

label="merge-queue"
stacked_marker="Stacked on #"

ensure_label() {
  gh label create "$label" --color 0E8A16 \
    --description "Ready for the merge agent: full local suites passed (docs/merging.md)" \
    >/dev/null 2>&1 || true
}

add() {
  local pr="${1:?usage: scripts/queue.sh add <pr> [<stacked-on-pr>]}" on="${2:-}"
  [[ "$(gh pr view "$pr" --json state --jq .state)" == "OPEN" ]] || {
    echo "✗ PR #$pr is not open." >&2
    exit 1
  }
  if [[ -n "$on" && "$(gh pr view "$on" --json state --jq .state)" == "MERGED" ]]; then
    on=""  # what it was built on has merged already, so it waits for nothing
  fi
  ensure_label
  # Not `gh pr edit --add-label`: it fails on some gh versions against GitHub's GraphQL API
  # over an unrelated deprecated field (Projects classic). The REST labels endpoint has no such
  # field, so it always works.
  gh api "repos/{owner}/{repo}/issues/$pr/labels" -f "labels[]=$label" >/dev/null
  local waits=""
  [[ -n "$on" ]] && waits=" ${stacked_marker}${on}: it lands after #${on}, then is brought up to date."
  gh pr comment "$pr" --body "**Queued for the merge agent** (\`$label\`): the full local suites passed, and the PR says what they printed.${waits} Only the merge agent merges (docs/merging.md)." >/dev/null
  echo "✓ PR #$pr queued${on:+, after #$on}."
}

list() {
  local prs
  prs="$(gh pr list --label "$label" --state open --limit 200 --json number --jq '.[].number' | sort -n)"
  if [[ -z "$prs" ]]; then
    echo "The merge queue is empty."
    return
  fi
  local pr on
  for pr in $prs; do
    # The latest "Stacked on #N" said on it, if that one is still open.
    on="$(gh pr view "$pr" --json comments --jq \
      "[.comments[].body | capture(\"${stacked_marker}(?<n>[0-9]+)\") | .n] | last // empty")"
    if [[ -n "$on" && "$(gh pr view "$on" --json state --jq .state)" != "OPEN" ]]; then
      on=""
    fi
    gh pr view "$pr" --json number,title,mergeStateStatus,statusCheckRollup --jq \
      "\"#\(.number) \(.mergeStateStatus) checks:\([.statusCheckRollup[] | (if (.conclusion // \"\") != \"\" then .conclusion else (.state // .status) end)] | group_by(.) | map(\"\(.[0])×\(length)\") | join(\",\"))${on:+ waits for #$on} | \(.title)\""
  done
}

case "${1:-}" in
  add) shift; add "$@" ;;
  list) list ;;
  *) echo "usage: scripts/queue.sh add <pr> [<stacked-on-pr>] | list" >&2; exit 2 ;;
esac
