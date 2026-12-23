#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${SCRIPT_DIR}"

LOCAL_BUILD=false
SERVICES=()
while [ "$#" -gt 0 ]; do
	case "$1" in
	--local-build) LOCAL_BUILD=true; shift ;;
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

# Fail closed: the stack declares its role and data directory explicitly (issue #765).
case "${FACTORY_INSTANCE_ROLE:-}" in
live | staging) ;;
*)
	echo "[ERROR] Set FACTORY_INSTANCE_ROLE to live or staging in ${SCRIPT_DIR}/.env." >&2
	exit 1
	;;
esac
if [ -z "${FACTORY_DATA_DIR:-}" ]; then
	echo "[ERROR] Set FACTORY_DATA_DIR to this stack's .data directory in ${SCRIPT_DIR}/.env." >&2
	exit 1
fi
if [ ! -d "${FACTORY_DATA_DIR}" ]; then
	# A missing directory would start an empty factory.db. Move the stack's data there first (issue #765, Phase 2).
	echo "[ERROR] FACTORY_DATA_DIR ${FACTORY_DATA_DIR} does not exist; the stack's .data must be in place before deploy." >&2
	exit 1
fi
# One stack file serves both stacks: the role selects that stack's services (docker-compose.stack.yml).
export COMPOSE_PROFILES="${FACTORY_INSTANCE_ROLE}"

CONTAINER_NAME="${DASHBOARD_CONTAINER_NAME:-factory-staging-web}"
BACKEND_CONTAINER="${FACTORY_BACKEND_CONTAINER_NAME:-factory-backend}"
COMPOSE_PROJECT="${DASHBOARD_COMPOSE_PROJECT:-sandbox-dashboard}"
COMPOSE_FILE="${FACTORY_COMPOSE_FILE:-docker-compose.stack.yml}"
COMPOSE_BUILD_FILE="${FACTORY_COMPOSE_BUILD_FILE:-docker-compose.build.yml}"

if ! docker network inspect dbhost-network >/dev/null 2>&1; then
	docker network create dbhost-network >/dev/null 2>&1 || true
fi

# Remove containers, images and data owned by the retired Automations and Testing features (ADR 0225).
cleanup_retired() {
	docker rm -f \
		factory-automation-worker factory-testing-worker \
		factory-staging-automation-worker factory-staging-testing-worker >/dev/null 2>&1 || true
	for filter in software-factory.automation-run software-factory.automation-run.staging; do
		ids=$(docker ps -aq --filter "label=${filter}" 2>/dev/null || true)
		if [ -n "${ids}" ]; then
			docker rm -f ${ids} >/dev/null 2>&1 || true
		fi
	done
	images=$(docker image ls --format '{{.Repository}}:{{.Tag}}' 2>/dev/null |
		grep -E 'software-factory-(automation-worker|automation-runtime|testing-runner):|^factory-automation-(runtime|worker):|^factory-staging-automation-runtime:|^factory-testing-worker:' || true)
	if [ -n "${images}" ]; then
		printf '%s\n' "${images}" | xargs -r docker image rm -f >/dev/null 2>&1 || true
	fi
	rm -rf "${FACTORY_DATA_DIR}/automations" "${FACTORY_DATA_DIR}/testing-reports" "${FACTORY_DATA_DIR}/testing-state" .testing-state \
		"${FACTORY_DATA_DIR}/automation-worker.heartbeat" "${FACTORY_DATA_DIR}/automation-worker.lock"
	local previous_testing_dir="" testing_dir=""
	if [ -f .env.previous ]; then
		previous_testing_dir=$(sed -n 's/^FACTORY_TESTING_HOST_STATE_DIR=//p' .env.previous | tail -n 1 | tr -d '"')
	fi
	testing_dir="${FACTORY_TESTING_HOST_STATE_DIR:-${previous_testing_dir:-/var/lib/factory-testing}}"
	case "${testing_dir}" in
	/ | "") ;;
	/*) rm -rf -- "${testing_dir}" >/dev/null 2>&1 || true ;;
	esac
}
cleanup_retired

if [ "${LOCAL_BUILD}" = true ] || [ "${LOCAL_BUILD_MODE:-}" = "1" ]; then
	if [ "${#SERVICES[@]}" -gt 0 ]; then
		docker compose -p "${COMPOSE_PROJECT}" -f "${COMPOSE_FILE}" -f "${COMPOSE_BUILD_FILE}" up -d --no-deps --build "${SERVICES[@]}"
	else
		docker compose -p "${COMPOSE_PROJECT}" -f "${COMPOSE_FILE}" -f "${COMPOSE_BUILD_FILE}" up -d --build --remove-orphans
	fi
else
	REGISTRY_TOKEN="${GHCR_TOKEN:-${GH_TOKEN:-}}"
	if [ -n "${REGISTRY_TOKEN}" ]; then
		printf '%s' "${REGISTRY_TOKEN}" | docker login ghcr.io -u "${GHCR_USERNAME:-x-access-token}" --password-stdin >/dev/null
	fi
	if [ "${#SERVICES[@]}" -gt 0 ]; then
		docker compose -p "${COMPOSE_PROJECT}" -f "${COMPOSE_FILE}" up -d --no-deps "${SERVICES[@]}"
	else
		docker compose -p "${COMPOSE_PROJECT}" -f "${COMPOSE_FILE}" pull
		docker compose -p "${COMPOSE_PROJECT}" -f "${COMPOSE_FILE}" up -d --remove-orphans
	fi
fi

HEALTH_CONTAINERS=("${BACKEND_CONTAINER}")
# Only stacks that define the web service (Preview Factory) have a dashboard web container to verify;
# the Production Factory host stack has no host web fallback.
compose_services="$(docker compose -p "${COMPOSE_PROJECT}" -f "${COMPOSE_FILE}" config --services 2>/dev/null || true)"
if printf '%s\n' "${compose_services}" | grep -qx 'factory-staging-web'; then
	HEALTH_CONTAINERS+=("${CONTAINER_NAME}")
fi
for cname in "${HEALTH_CONTAINERS[@]}"; do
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
		docker compose -p "${COMPOSE_PROJECT}" -f "${COMPOSE_FILE}" logs --tail=40 >&2 || true
		echo "[ERROR] ${cname} failed health check." >&2
		exit 1
	fi
done
