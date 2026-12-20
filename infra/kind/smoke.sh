#!/usr/bin/env bash
# Install the Helm chart on a throwaway kind cluster and run its smoke and leakage test.
#   KEEP=1        keep the cluster afterwards (default: delete it)
#   SKIP_BUILD=1  reuse secure-rag-{api,web}:kind images already built
#   DEADLINE=1200 overall limit in seconds; a watchdog stops the run and the cluster is deleted
set -euo pipefail
cd "$(dirname "$0")/../.."
CLUSTER="${CLUSTER:-secure-rag}"
NS=rag
TAG=kind
DEADLINE="${DEADLINE:-1200}"

# Watchdog: signal this script, then stop whatever command it is waiting on, so a hung step
# cannot block the trap below (bash runs traps only after the foreground command returns).
( sleep "$DEADLINE"; echo "smoke test hit its ${DEADLINE}s deadline" >&2; kill -TERM $$; pkill -TERM -P $$ ) 2>/dev/null &
WATCHDOG=$!

cleanup() {
  pkill -P "$WATCHDOG" 2>/dev/null || true
  kill "$WATCHDOG" 2>/dev/null || true
  [[ "${KEEP:-0}" == 1 ]] || kind delete cluster --name "$CLUSTER" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 124' INT TERM

step() { printf '\n[%s] %s\n' "$(date +%H:%M:%S)" "$*"; }

if [[ "${SKIP_BUILD:-0}" != 1 ]]; then
  step "building images"
  docker build -q -t "secure-rag-api:$TAG" -f backend/Dockerfile .
  docker build -q -t "secure-rag-web:$TAG" --build-arg NEXT_PUBLIC_API_URL=http://localhost:8103 frontend
fi

step "creating cluster $CLUSTER"
kind get clusters 2>/dev/null | grep -qx "$CLUSTER" || kind create cluster --name "$CLUSTER" --wait 120s

step "loading images"
kind load docker-image --name "$CLUSTER" "secure-rag-api:$TAG" "secure-rag-web:$TAG"

step "installing chart (waits for the seed job: migrations and corpus ingestion)"
helm upgrade --install rag infra/helm/secure-rag -n "$NS" --create-namespace \
  --set api.image.repository=secure-rag-api --set api.image.tag="$TAG" --set api.image.pullPolicy=Never \
  --set web.image.repository=secure-rag-web --set web.image.tag="$TAG" --set web.image.pullPolicy=Never \
  --set api.replicas=1 --set web.replicas=1 \
  --wait --wait-for-jobs --timeout 12m

kubectl -n "$NS" get pods
step "checking the API pod holds no owner credentials"
if kubectl -n "$NS" get deploy rag-secure-rag-api -o jsonpath='{.spec.template.spec.containers[0].env}' | grep -q 'rag-secure-rag-owner'; then
  echo "API deployment references the owner secret" >&2
  exit 1
fi

step "running helm test"
helm test rag -n "$NS" --logs --timeout 5m

restarts=$(kubectl -n "$NS" get pods -l app.kubernetes.io/component=api -o jsonpath='{.items[*].status.containerStatuses[*].restartCount}')
step "kind smoke test passed (api container restarts: ${restarts:-0})"
