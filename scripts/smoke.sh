#!/usr/bin/env bash
# Smoke test a running deployment. Usage: scripts/smoke.sh [base_url] [public_url]
# Sign-in checks log in as synthetic test users with $DEPLOY_TEST_USER_PASSWORD.
# Exits non-zero on the first failed assertion.
set -euo pipefail
BASE="${1:-http://127.0.0.1:8080}"
PUBLIC="${2:-http://localhost:8080}"
ISSUER="$PUBLIC/auth/realms/ri-eligibility"
HERE="$(cd "$(dirname "$0")" && pwd)"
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
[[ "$(body /api/healthz)" == '{"status":"ok","demo_mode":'* ]] && ok "API healthz through the proxy" || fail "API healthz failed"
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

# Sign-in: Keycloak behind the same origin, real logins as synthetic users, roles enforced.
[[ "$(body /auth/realms/ri-eligibility/.well-known/openid-configuration)" == *"\"issuer\":\"$ISSUER\""* ]] \
  && ok "identity provider discovery at /auth with the public issuer" || fail "OIDC discovery wrong"
[[ "$(status /api/v1/me)" == 401 ]] && ok "API refuses requests without a token" || fail "unauthenticated request not 401"
login() { python3 "$HERE/oidc_login.py" --issuer "$ISSUER" --redirect "$PUBLIC/" --user "$1" \
  --password "${DEPLOY_TEST_USER_PASSWORD:?set DEPLOY_TEST_USER_PASSWORD}"; }
worker="$(login worker1)" || fail "worker1 could not sign in"
auditor="$(login auditor1)" || fail "auditor1 could not sign in"
authed() { curl -s -o /dev/null -w '%{http_code}' --max-time 10 -H "Authorization: Bearer $1" "$BASE$2"; }
[[ "$(curl -fsS --max-time 10 -H "Authorization: Bearer $worker" "$BASE/api/v1/me")" == *'"roles":["eligibility_worker"]'* ]] \
  && ok "worker1 signs in and the API sees the eligibility_worker role" || fail "worker1 /me wrong"
history="/api/v1/audit/people/00000000-0000-4000-8000-000000000001/access-history"
[[ "$(authed "$worker" "$history")" == 403 ]] && ok "worker1 may not read the audit log" || fail "worker1 not denied"
[[ "$(authed "$auditor" "$history")" == 200 ]] && ok "auditor1 may read the audit log" || fail "auditor1 denied"
replay="/api/v1/determinations/00000000-0000-4000-8000-000000000099/replay"
posted() { curl -s -o /dev/null -w '%{http_code}' --max-time 10 -X POST -H "Authorization: Bearer $1" "$BASE$2"; }
[[ "$(posted "$worker" "$replay")" == 404 ]] \
  && ok "worker1 may replay determinations (unknown id is 404 under row-level security)" \
  || fail "replay endpoint wrong"

# The policy manual: public, static, script-free.
[[ "$(body /manual/)" == *"is not an official publication of the State of Rhode Island"* ]] \
  && ok "policy manual served at /manual/ with its independence notice" || fail "manual missing"
[[ "$(header /manual/ content-security-policy)" == "default-src 'none'; style-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'" ]] \
  && ok "policy manual has a script-free CSP" || fail "manual CSP wrong"
[[ "$(body /manual/parameters/federal.ssi.html)" == *'$1,029'* && "$(status /manual/no-such-page.html)" == 404 ]] \
  && ok "manual shows the federal figures; unknown manual pages are 404" || fail "manual content wrong"

echo "All $pass smoke checks passed against $BASE"
