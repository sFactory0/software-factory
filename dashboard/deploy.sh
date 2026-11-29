#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${SCRIPT_DIR}"

LOCAL_BUILD=false
for arg in "$@"; do
  case "${arg}" in
    --local-build) LOCAL_BUILD=true ;;
  esac
done

if ! command -v docker >/dev/null 2>&1; then
  echo "[ERROR] Docker is required." >&2
  exit 1
fi

if ! docker compose version >/dev/null 2>&1; then
  echo "[ERROR] 'docker compose' (V2) plugin is required." >&2
  exit 1
fi

if [ ! -f ".env" ]; then
  echo "[ERROR] Missing ${SCRIPT_DIR}/.env (WEB_UI_USERNAME, WEB_UI_PASSWORD)." >&2
  exit 1
fi

set -a
# shellcheck disable=SC1091
source .env
if [ -f ".ghcr.env" ]; then
  # shellcheck disable=SC1091
  source .ghcr.env
  rm -f .ghcr.env
fi
set +a

CONTAINER_NAME="${DASHBOARD_CONTAINER_NAME:-sandbox-dashboard-web}"
BACKEND_CONTAINER="${FACTORY_BACKEND_CONTAINER_NAME:-factory-backend}"
COMPOSE_PROJECT="${DASHBOARD_COMPOSE_PROJECT:-sandbox-dashboard}"

mkdir -p "${SCRIPT_DIR}/.data"

if ! docker network inspect dbhost-network >/dev/null 2>&1; then
  docker network create dbhost-network >/dev/null 2>&1 || true
fi

if [ "${LOCAL_BUILD}" = true ] || [ "${LOCAL_BUILD_MODE:-}" = "1" ]; then
  docker compose -p "${COMPOSE_PROJECT}" -f docker-compose.prod.yml -f docker-compose.build.yml up -d --build --remove-orphans
else
  REGISTRY_TOKEN="${GHCR_TOKEN:-${GH_TOKEN:-}}"
  if [ -n "${REGISTRY_TOKEN}" ]; then
    printf '%s' "${REGISTRY_TOKEN}" | docker login ghcr.io -u "${GHCR_USERNAME:-x-access-token}" --password-stdin >/dev/null
  fi
  docker compose -p "${COMPOSE_PROJECT}" -f docker-compose.prod.yml pull
  docker compose -p "${COMPOSE_PROJECT}" -f docker-compose.prod.yml up -d --remove-orphans
fi

for cname in "${BACKEND_CONTAINER}" "${CONTAINER_NAME}"; do
  healthy=false
  for _ in $(seq 1 60); do
    status="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "${cname}" 2>/dev/null || true)"
    if [ "${status}" = "healthy" ]; then
      echo "${cname} is healthy."
      healthy=true
      break
    fi
    sleep 1
  done
  if [ "${healthy}" != true ]; then
    docker compose -p "${COMPOSE_PROJECT}" -f docker-compose.prod.yml logs --tail=40 >&2 || true
    echo "[ERROR] ${cname} failed health check." >&2
    exit 1
  fi
done
