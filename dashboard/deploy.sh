#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${SCRIPT_DIR}"

LOCAL_BUILD=false
WITH_TESTING_WORKER=false
SERVICES=()
while [ "$#" -gt 0 ]; do
	case "$1" in
	--local-build) LOCAL_BUILD=true; shift ;;
	--with-testing-worker) WITH_TESTING_WORKER=true; shift ;;
	--service) SERVICES+=("$2"); shift 2 ;;
	*) shift ;;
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

if [ "${FACTORY_ENABLE_TESTING_WORKER:-}" = "1" ]; then
	WITH_TESTING_WORKER=true
fi

CONTAINER_NAME="${DASHBOARD_CONTAINER_NAME:-factory-staging-web}"
BACKEND_CONTAINER="${FACTORY_BACKEND_CONTAINER_NAME:-factory-backend}"
WORKER_CONTAINER="${FACTORY_AUTOMATION_WORKER_CONTAINER_NAME:-factory-automation-worker}"
TESTING_CONTAINER="${FACTORY_TESTING_WORKER_CONTAINER_NAME:-factory-testing-worker}"
COMPOSE_PROJECT="${DASHBOARD_COMPOSE_PROJECT:-sandbox-dashboard}"
COMPOSE_FILE="${FACTORY_COMPOSE_FILE:-docker-compose.prod.yml}"
COMPOSE_BUILD_FILE="${FACTORY_COMPOSE_BUILD_FILE:-docker-compose.build.yml}"
PROFILE_ARGS=()
if [ "${WITH_TESTING_WORKER}" = true ]; then
	PROFILE_ARGS=(--profile testing)
fi

mkdir -p "${SCRIPT_DIR}/.data"

if ! docker network inspect dbhost-network >/dev/null 2>&1; then
	docker network create dbhost-network >/dev/null 2>&1 || true
fi

if [ "${LOCAL_BUILD}" = true ] || [ "${LOCAL_BUILD_MODE:-}" = "1" ]; then
	AUTOMATION_RUNTIME_IMAGE="${FACTORY_AUTOMATION_BASE_IMAGE:-factory-automation-runtime:local}"
	docker build --force-rm -f .backend-src/sandboxes/automation-runtime/Dockerfile \
		-t "${AUTOMATION_RUNTIME_IMAGE}" .backend-src
	export FACTORY_AUTOMATION_BASE_IMAGE="${AUTOMATION_RUNTIME_IMAGE}"
	if [ "${#SERVICES[@]}" -gt 0 ]; then
		docker compose -p "${COMPOSE_PROJECT}" -f "${COMPOSE_FILE}" -f "${COMPOSE_BUILD_FILE}" "${PROFILE_ARGS[@]}" up -d --no-deps --build "${SERVICES[@]}"
	else
		docker compose -p "${COMPOSE_PROJECT}" -f "${COMPOSE_FILE}" -f "${COMPOSE_BUILD_FILE}" "${PROFILE_ARGS[@]}" up -d --build --remove-orphans
	fi
else
	REGISTRY_TOKEN="${GHCR_TOKEN:-${GH_TOKEN:-}}"
	if [ -n "${REGISTRY_TOKEN}" ]; then
		printf '%s' "${REGISTRY_TOKEN}" | docker login ghcr.io -u "${GHCR_USERNAME:-x-access-token}" --password-stdin >/dev/null
	fi
	if [ "${#SERVICES[@]}" -gt 0 ]; then
		docker compose -p "${COMPOSE_PROJECT}" -f "${COMPOSE_FILE}" "${PROFILE_ARGS[@]}" up -d --no-deps "${SERVICES[@]}"
	else
		docker pull "${FACTORY_AUTOMATION_BASE_IMAGE:-ghcr.io/youngmahesh/software-factory-automation-runtime:latest}"
		docker compose -p "${COMPOSE_PROJECT}" -f "${COMPOSE_FILE}" "${PROFILE_ARGS[@]}" pull
		docker compose -p "${COMPOSE_PROJECT}" -f "${COMPOSE_FILE}" "${PROFILE_ARGS[@]}" up -d --remove-orphans
	fi
fi

HEALTH_CONTAINERS=("${BACKEND_CONTAINER}" "${WORKER_CONTAINER}")
# Only stacks that define the web service (Staging Factory) have a dashboard web container to verify;
# the Live Factory host stack has no host web fallback.
compose_services="$(docker compose -p "${COMPOSE_PROJECT}" -f "${COMPOSE_FILE}" "${PROFILE_ARGS[@]}" config --services 2>/dev/null || true)"
if printf '%s\n' "${compose_services}" | grep -qx 'web'; then
	HEALTH_CONTAINERS+=("${CONTAINER_NAME}")
fi
if [ "${WITH_TESTING_WORKER}" = true ]; then
	HEALTH_CONTAINERS+=("${TESTING_CONTAINER}")
fi
for cname in "${HEALTH_CONTAINERS[@]}"; do
	healthy=false
	for _ in $(seq 1 60); do
		status="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "${cname}" 2>/dev/null || true)"
		if [ "${status}" = "healthy" ] || { [ "${cname}" = "${TESTING_CONTAINER}" ] && [ "${status}" = "running" ]; }; then
			echo "${cname} is healthy."
			healthy=true
			break
		fi
		sleep 1
	done
	if [ "${healthy}" != true ]; then
		docker compose -p "${COMPOSE_PROJECT}" -f "${COMPOSE_FILE}" "${PROFILE_ARGS[@]}" logs --tail=40 >&2 || true
		echo "[ERROR] ${cname} failed health check." >&2
		exit 1
	fi
done
