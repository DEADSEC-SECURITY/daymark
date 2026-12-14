#!/usr/bin/env bash
# Smoke-test this checkout with a clean database and the images built by CI.
set -euo pipefail
cd "$(dirname "$0")/.."
work=$(mktemp -d)
mkdir "$work"/{deploy,backend}
cp compose*.yaml .env.compose.example .env.example "$work/"
cp deploy/init-compose.sh "$work/deploy/"
cd "$work"
COMPOSE_PROJECT_NAME="daymark-test-$(openssl rand -hex 8)"
export COMPOSE_PROJECT_NAME
cleanup() {
  docker compose down -v || true
  rm -rf -- "$work"
}
trap cleanup EXIT
bash deploy/init-compose.sh
if bash deploy/init-compose.sh; then
  echo 'Initialization must refuse to replace existing settings' >&2
  exit 1
fi

# Verify defaults independently from the local CI image overrides.
export DAYMARK_VERSION=v1.2.3-test
docker compose config --format json | python3 -c '
import json, sys
services = json.load(sys.stdin)["services"]
for name in ("api", "migrate", "worker", "scheduler", "web"):
    target = "frontend" if name == "web" else "backend"
    assert services[name]["image"] == f"ghcr.io/deadsec-security/daymark-{target}:v1.2.3-test"
    assert "build" not in services[name]
for name in ("postgres", "redis"):
    assert not services[name].get("ports")
'
docker compose -f compose.yaml -f compose.app.yaml config --quiet
docker compose -f compose.yaml -f compose.build.yaml config --quiet
docker compose -f compose.yaml -f compose.dev.yaml config --quiet

export DAYMARK_BACKEND_IMAGE=daymark-backend:local
export DAYMARK_FRONTEND_IMAGE=daymark-frontend:local
docker compose up -d --no-build --wait --wait-timeout 150
curl -fsS http://127.0.0.1:4200/api/health
curl -fsS http://127.0.0.1:4200/api/auth/options | python3 -c '
import json, sys
options = json.load(sys.stdin)
assert options["local"] and not options["sso"]
'
docker compose exec -T worker celery -A daymark.worker:celery inspect ping --timeout=5
docker compose exec -T scheduler sh -c 'test -f /tmp/daymark-beat || test -f /tmp/daymark-beat.db'
