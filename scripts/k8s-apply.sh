#!/usr/bin/env bash
# Bring a cluster to what an overlay says, in the order a new version needs: what it stands on,
# the migrations to their end, then the new copies, a few at a time. When the migrations fail,
# the version that was running goes on running.
#   KUBECTL="kubectl --context my-cluster" scripts/k8s-apply.sh path/to/overlay [api-image web-image]
set -euo pipefail
OVERLAY="$1"
read -ra KUBECTL <<< "${KUBECTL:-kubectl}"
NS=ri-eligibility
k() { "${KUBECTL[@]}" "$@"; }

rendered="$(mktemp)"
trap 'rm -f "$rendered"' EXIT
# It holds the overlay's secrets, so only this user may read it (mktemp makes it 0600).
k kustomize --load-restrictor LoadRestrictionsNone "$OVERLAY" > "$rendered"
if [[ -n "${2:-}" ]]; then
  sed -i -E "s#(image: )rie-api\$#\1$2#; s#(image: )rie-web\$#\1$3#" "$rendered"
fi

# Settings and secrets have a hash in their names, so the copies running keep the ones they have.
k apply -f - -l '!app,!rie-step' < "$rendered" >/dev/null
k apply -f - -l 'rie-step=before' < "$rendered" >/dev/null
for waited in $(k -n $NS get deployment -l rie-step=before -o name); do
  k -n $NS rollout status "$waited" --timeout=900s
done

k -n $NS delete job migrate --ignore-not-found >/dev/null
k apply -f - -l 'rie-step=migrate' < "$rendered" >/dev/null
for _ in $(seq 900); do
  state="$(k -n $NS get job migrate -o jsonpath='{range .status.conditions[?(@.status=="True")]}{.type} {end}')"
  case "$state" in
    *Failed*) k -n $NS logs job/migrate --tail=50 >&2; echo "✗ the migrations failed: nothing else was changed" >&2; exit 1 ;;
    *Complete*) break ;;
  esac
  sleep 2
done
[[ "$state" == *Complete* ]] || { echo "✗ the migrations did not finish" >&2; exit 1; }
echo "✓ migrations done"

k apply -f - -l 'app,!rie-step' < "$rendered" >/dev/null
for waited in $(k -n $NS get deployment -l '!rie-step' -o name); do
  k -n $NS rollout status "$waited" --timeout=900s
done
