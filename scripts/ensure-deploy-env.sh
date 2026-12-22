#!/usr/bin/env bash
# Create or top up .env.deploy with random local secrets. Existing values are never changed
# (changing DEPLOY_PII_KEY would make already-encrypted local data unreadable).
set -euo pipefail
FILE="${1:-.env.deploy}"
umask 077
touch "$FILE"
add() {
  if ! grep -q "^$1=" "$FILE"; then
    printf '%s=%s\n' "$1" "$2" >> "$FILE"
    echo "added $1 to $FILE"
  fi
}
add DEPLOY_DB_PASSWORD "$(openssl rand -hex 24)"
# The API's least-privilege database role (the owner password above is for migrations only).
add DEPLOY_APP_DB_PASSWORD "$(openssl rand -hex 24)"
add DEPLOY_SECRET_KEY "$(openssl rand -hex 32)"
add DEPLOY_PII_KEY "$(openssl rand -base64 32)"
add DEPLOY_BLIND_INDEX_KEY "$(openssl rand -base64 32)"
add DEPLOY_KC_ADMIN_PASSWORD "$(openssl rand -hex 16)"
# Shared password of the synthetic test users (worker1, auditor1, ...) in local Keycloak.
add DEPLOY_TEST_USER_PASSWORD "$(openssl rand -hex 12)"
# Their shared authenticator secret: every sign-in needs a second factor (scripts/totp.py).
add DEPLOY_TEST_OTP_SECRET "$(openssl rand -hex 20)"
