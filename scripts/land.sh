#!/usr/bin/env bash
# Wait for a pull request's checks, then squash-merge it when they all pass — so nobody has to
# poll a ~20-minute CI run by hand. Merges with --admin because this repo's branch protection
# requires an approving review that this solo workflow does not provide; CI staying green is the
# gate. Deletes the merged branch.
#
# Usage: scripts/land.sh <pr-number>   (or: make land PR=<pr-number>)
set -euo pipefail

pr="${1:?usage: scripts/land.sh <pr-number>}"
pending='IN_PROGRESS|QUEUED|PENDING|EXPECTED|WAITING|REQUESTED'

echo "Waiting for CI on PR #$pr …"
sleep 30  # let the checks register before the first poll
while :; do
  states="$(gh pr view "$pr" --json statusCheckRollup \
    --jq '.statusCheckRollup[] | (.status // .state)')"
  # Keep waiting while any check is pending, and also until checks have registered at all —
  # an empty rollup early on must not read as "all green".
  if [[ -z "$states" ]] || grep -qE "$pending" <<<"$states"; then
    sleep 20
    continue
  fi
  break
done

bad="$(gh pr view "$pr" --json statusCheckRollup --jq \
  '[.statusCheckRollup[] | (.conclusion // .state)
    | select(. != "SUCCESS" and . != "NEUTRAL" and . != "SKIPPED")] | length')"
if [[ "$bad" != "0" ]]; then
  echo "✗ PR #$pr has failing checks:" >&2
  gh pr view "$pr" --json statusCheckRollup --jq \
    '.statusCheckRollup[] | select((.conclusion // .state) != "SUCCESS")
     | "  \(.name // .context): \(.conclusion // .state)"' >&2
  exit 1
fi

echo "✓ all checks green — merging PR #$pr"
gh pr merge "$pr" --squash --delete-branch --admin
echo "✓ merged. Run: git checkout main && git pull"
