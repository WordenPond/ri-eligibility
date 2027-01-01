#!/usr/bin/env bash
# The Kubernetes manifests on a throwaway cluster on this machine (k3s, one container), with
# SYNTHETIC DATA ONLY: docs/architecture/scaling.md.
#   scripts/k8s-local.sh up TAG | check | down
set -euo pipefail
cd "$(dirname "$0")/.."
NODE=rie-k8s
IMAGE=rancher/k3s:v1.37.4-k3s1@sha256:df13d70f3ae9f8b4fc60516ef6c78d6f7da7367e41016611ed9a7f2e9b804f9a
# kubectl comes with the image, and reads the manifests from /repo in the container.
export KUBECTL="docker exec -i -w /repo $NODE kubectl"
URL=http://localhost:8090
NS=ri-eligibility
ENV_FILE=.env.deploy

secrets() {
  scripts/ensure-deploy-env.sh $ENV_FILE
  set -a; . ./$ENV_FILE; set +a
  umask 077
  local at=deploy/k8s/local
  cat > $at/.env.api <<END
DATABASE_URL=postgresql://rie_api:$DEPLOY_APP_DB_PASSWORD@db:5432/rie
SECRET_KEY=$DEPLOY_SECRET_KEY
PII_KEYS={"local1":"$DEPLOY_PII_KEY"}
PII_ACTIVE_KEY_ID=local1
BLIND_INDEX_KEY=$DEPLOY_BLIND_INDEX_KEY
RELEASE_REF=$1
END
  echo "MIGRATION_DATABASE_URL=postgresql://rie:$DEPLOY_DB_PASSWORD@db:5432/rie" > $at/.env.migrate
  printf 'POSTGRES_USER=rie\nPOSTGRES_DB=rie\nPOSTGRES_PASSWORD=%s\n' "$DEPLOY_DB_PASSWORD" > $at/.env.db
  cat > $at/.env.keycloak <<END
KC_BOOTSTRAP_ADMIN_USERNAME=admin
KC_BOOTSTRAP_ADMIN_PASSWORD=$DEPLOY_KC_ADMIN_PASSWORD
RIE_TEST_USER_PASSWORD=$DEPLOY_TEST_USER_PASSWORD
RIE_TEST_OTP_SECRET=$DEPLOY_TEST_OTP_SECRET
END
}

up() {
  secrets "$1"
  if ! docker inspect $NODE >/dev/null 2>&1; then
    # Privileged, as a Kubernetes node is. Only web's port is published, on this machine only.
    docker run -d --name $NODE --hostname $NODE --privileged --tmpfs /run --tmpfs /var/run \
      -v "$PWD:/repo:ro" -p 127.0.0.1:8090:30080 "$IMAGE" \
      server --disable traefik --disable servicelb >/dev/null
  fi
  docker start $NODE >/dev/null
  for _ in $(seq 120); do
    if $KUBECTL get nodes 2>/dev/null | grep -q ' Ready'; then break; fi
    sleep 2
  done
  # The node gets our images from this machine; nothing is pushed anywhere. It pulls the public ones.
  docker save "rie-api:$1" "rie-web:$1" | docker exec -i $NODE ctr images import - >/dev/null
  scripts/k8s-apply.sh deploy/k8s/local "rie-api:$1" "rie-web:$1"
}

smoke() {
  set -a; . ./$ENV_FILE; set +a
  SMOKE_PSQL="$KUBECTL -n $NS exec -i deploy/db -- psql -U rie -d rie" scripts/smoke.sh $URL $URL
}

# What the manifests promise, tried on the running cluster.
check() {
  read -ra K <<< "$KUBECTL"
  smoke
  # Only web reaches the API: the same request from a pod with another name gets no answer.
  probe() {
    "${K[@]}" -n $NS exec "deploy/$1" -- "${@:2}" >/dev/null 2>&1
  }
  probe web wget -qO- -T 3 http://api:8000/healthz && echo "✓ web reaches the API" \
    || { echo "✗ web can't reach the API" >&2; exit 1; }
  # The database's pod can reach web, so that it can't reach the API is the policy's doing.
  probe db bash -c 'timeout 10 bash -c "</dev/tcp/web/8080"' \
    && ! probe db bash -c 'timeout 10 bash -c "</dev/tcp/api/8000"' \
    && echo "✓ no other pod reaches the API" \
    || { echo "✗ another pod reaches the API, or the test pod reaches nothing" >&2; exit 1; }
  # Users notice nothing while a copy is stopped, one is added and a new version starts.
  scripts/steady.py $URL --user worker1 --user supervisor1 -- bash -ec "
    $KUBECTL -n $NS delete \$($KUBECTL -n $NS get pod -l app=api -o name | head -1)
    $KUBECTL -n $NS scale deployment/api --replicas=3
    $KUBECTL -n $NS rollout restart deployment/api deployment/web
    $KUBECTL -n $NS rollout status deployment/api --timeout=300s
    $KUBECTL -n $NS rollout status deployment/web --timeout=300s"
  bad="$("${K[@]}" -n $NS exec -i deploy/db -- psql -U rie -d rie -Atc 'SELECT count(*) FROM rie_audit_verify()')"
  [[ "$bad" == 0 ]] && echo "✓ the audit log's chain is whole" || { echo "✗ audit chain: $bad problems" >&2; exit 1; }
}

case "${1:-}" in
  up) up "$2"; echo "Kubernetes on this machine: $URL (make k8s-check, make k8s-down)" ;;
  check) check ;;
  down) docker rm -fv $NODE; rm -f deploy/k8s/local/.env.* ;;
  *) echo "usage: $0 up TAG | check | down" >&2; exit 2 ;;
esac
