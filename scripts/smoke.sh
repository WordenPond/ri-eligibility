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
# Exits 3 when a second factor is asked for, 0 with a token (set -e: so read the code with ||).
asked=0
python3 "$HERE/oidc_login.py" --issuer "$ISSUER" --redirect "$PUBLIC/" --user applicant1 \
  --password "$DEPLOY_TEST_USER_PASSWORD" --password-only >/dev/null 2>&1 || asked=$?
[[ $asked == 3 ]] && ok "a password alone gets no token: a second factor is asked for" \
  || fail "a password alone: expected a second factor to be asked for, got exit $asked"
worker="$(login worker1)" || fail "worker1 could not sign in"
auditor="$(login auditor1)" || fail "auditor1 could not sign in"
authed() { curl -s -o /dev/null -w '%{http_code}' --max-time 10 -H "Authorization: Bearer $1" "$BASE$2"; }
[[ "$(curl -fsS --max-time 10 -H "Authorization: Bearer $worker" "$BASE/api/v1/me")" == *'"roles":["eligibility_worker"]'* ]] \
  && ok "worker1 signs in and the API sees the eligibility_worker role" || fail "worker1 /me wrong"
history="/api/v1/audit/people/00000000-0000-4000-8000-000000000001/access-history"
[[ "$(authed "$worker" "$history")" == 403 ]] && ok "worker1 may not read the audit log" || fail "worker1 not denied"
[[ "$(authed "$auditor" "$history")" == 200 ]] && ok "auditor1 may read the audit log" || fail "auditor1 denied"
# Neither a forged X-Forwarded-For nor a forged X-Request-ID may reach the audit log: the refusal
# above is itself an audit event, found by the request ID the API answered with. Needs the local
# deploy's database (docker).
forged_rid="$(python3 -c 'import uuid; print(uuid.uuid4())')"
rid_seen="$(curl -sS -D - -o /dev/null --max-time 10 -H "Authorization: Bearer $worker" \
  -H "X-Request-ID: $forged_rid" -H "X-Forwarded-For: 203.0.113.250" "$BASE$history" \
  | tr -d '\r' | grep -i '^x-request-id:' | cut -d' ' -f2-)"
[[ "$rid_seen" =~ ^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$ && "$rid_seen" != "$forged_rid" ]] \
  && ok "the API makes its own request ID, never the client's" \
  || fail "request ID taken from the client: '${rid_seen}'"
# SMOKE_PSQL: another way to that database (scripts/k8s-local.sh).
audit_sql() {
  if [[ -n "${SMOKE_PSQL:-}" ]]; then
    $SMOKE_PSQL -Atc "$1"
    return
  fi
  docker compose -f "$HERE/../docker-compose.deploy.yml" --env-file "$HERE/../.env.deploy" \
    exec -T db sh -c "psql -U \"\$POSTGRES_USER\" -d \"\$POSTGRES_DB\" -Atc \"$1\""
}
recorded_ip="$(audit_sql "SELECT host(client_ip) FROM audit_event WHERE request_id = '$rid_seen'")"
forged_rows="$(audit_sql "SELECT count(*) FROM audit_event WHERE request_id = '$forged_rid'")"
[[ -n "$recorded_ip" && "$recorded_ip" != *203.0.113.250* && "$forged_rows" == 0 ]] \
  && ok "a forged X-Forwarded-For is not recorded as the audit client IP" \
  || fail "audit client IP for a forged X-Forwarded-For: '${recorded_ip}', forged request ID rows: ${forged_rows}"
[[ "$recorded_ip" != "${DEPLOY_EDGE_IP:-172.31.250.2}" ]] \
  && ok "the audit log has the user's address, not the load balancer's" \
  || fail "the audit log has the load balancer's address"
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
