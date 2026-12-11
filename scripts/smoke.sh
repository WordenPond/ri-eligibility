#!/usr/bin/env bash
# Smoke test a running deployment. Usage: scripts/smoke.sh [base_url]
# Exits non-zero on the first failed assertion.
set -euo pipefail
BASE="${1:-http://127.0.0.1:8080}"
pass=0

fail() { echo "✗ $1" >&2; exit 1; }
ok() { echo "✓ $1"; pass=$((pass + 1)); }

body() { curl -fsS --max-time 10 "$BASE$1"; }
status() { curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$BASE$1"; }
header() { curl -sS -D - -o /dev/null --max-time 10 "$BASE$1" | tr -d '\r' | grep -i "^$2:" | cut -d' ' -f2-; }

[[ "$(body /)" == *'<div id="root"></div>'* ]] && ok "frontend serves the SPA shell" || fail "frontend shell missing"
[[ "$(status /some/deep/route)" == 200 ]] && ok "SPA fallback for client-side routes" || fail "deep route not served"
[[ "$(header / content-security-policy)" == *"frame-ancestors 'none'"* ]] && ok "frontend CSP present" || fail "frontend CSP missing"
[[ "$(header / x-frame-options)" == "DENY" ]] && ok "frontend X-Frame-Options DENY" || fail "X-Frame-Options missing"
[[ "$(body /api/healthz)" == '{"status":"ok"}' ]] && ok "API healthz through the proxy" || fail "API healthz failed"
[[ "$(body /api/readyz)" == '{"status":"ok","database":"up"}' ]] && ok "API readyz: database up" || fail "API readyz failed"
[[ "$(header /api/healthz content-security-policy)" == "default-src 'none'; frame-ancestors 'none'" ]] \
  && ok "API keeps its strict CSP behind the proxy" || fail "API CSP wrong"
[[ "$(curl -sS -D - -o /dev/null --max-time 10 "$BASE/api/healthz" | grep -ci '^content-security-policy:')" == 1 ]] \
  && ok "API sends exactly one CSP header (no proxy duplication)" || fail "duplicate CSP headers on API"
[[ "$(header /assets/ content-security-policy)$(header / content-security-policy)" == *"default-src 'self'"* ]] \
  && ok "SPA routes carry the frontend CSP" || fail "SPA CSP missing"
rid="$(header /api/healthz x-request-id)"
[[ "$rid" =~ ^[0-9a-f-]{36}$ ]] && ok "API returns a request ID" || fail "request ID missing"
[[ "$(body /api/openapi.json)" == *'"/healthz"'* ]] && ok "OpenAPI spec reachable at /api/openapi.json" || fail "OpenAPI spec missing"
[[ "$(body /api/docs)" == *"/api/openapi.json"* ]] && ok "Swagger UI points at the prefixed spec" || fail "docs not prefix-aware"
[[ "$(status /api/does-not-exist)" == 404 ]] && ok "unknown API route is 404" || fail "unknown route not 404"

echo "All $pass smoke checks passed against $BASE"
