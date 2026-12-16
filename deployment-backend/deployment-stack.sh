#!/usr/bin/env bash
# Installs one Core Deployment Stack revision (ADR 0215 amendment).
#
#   deployment-stack.sh <run-id> <pinned-commit>
#
# Runs on the Factory Host, detached from the containers it replaces. Factory Backend staged the pinned compose,
# environment and dashboard fallback files in incoming/ directories. This script pauses new deployment jobs, waits
# for quiescence, pulls and installs Deployment Backend and the Deployment Dashboard host fallback, verifies both, and
# writes a status file. A failure after either swap restores both previous stacks and verifies the previous backend.
set -euo pipefail

ROOT="${DEPLOYMENT_BACKEND_ROOT:-/opt/deployment-backend}"
DEPLOYER_ROOT="${DEPLOYER_ROOT:-/opt/dashboard-deployer}"
DEPLOYER_CONTAINER="${DEPLOYER_CONTAINER:-dashboard-deployer-web}"
PORT="${DEPLOYMENT_BACKEND_PORT:-18001}"
QUIESCE_SECONDS="${DEPLOYMENT_BACKEND_QUIESCE_SECONDS:-1200}"
HEALTH_SECONDS="${DEPLOYMENT_BACKEND_HEALTH_SECONDS:-300}"
POLL_SECONDS="${DEPLOYMENT_BACKEND_POLL_SECONDS:-5}"

RUN_ID="${1:?run id is required}"
PINNED="${2:?pinned commit is required}"

STATE_DIR="$ROOT/.data/state"
STATUS="$STATE_DIR/deployment-stack-$RUN_ID.status"
PAUSED=0
log() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"; }
clean() { printf '%s' "$1" | tr '\n\r' '  '; }
write_status() { # STATUS LABEL HOST_VERIFIED [ERROR]
	mkdir -p "$STATE_DIR"
	local tmp="$STATUS.tmp"
	printf 'STATUS=%s\nLABEL=%s\nHOST_VERIFIED=%s\nERROR=%s\n' \
		"$1" "$(clean "$2")" "$3" "$(clean "${4:-}")" >"$tmp"
	mv -f "$tmp" "$STATUS"
}
operator() { # WORKER_IMAGE ARGS...
	local image="$1"
	shift
	docker run --rm -v "$ROOT/.data/state:/state" -v "$ROOT/.data/snapshots:/snapshots" \
		--entrypoint python "$image" -m sandbox.deployment_cli._operator "$@"
}
resume_queue() { # WORKER_IMAGE
	operator "$1" resume >/dev/null 2>&1 || return 1
	PAUSED=0
}
fail_before_swap() {
	if [ "$PAUSED" = "1" ] && [ -n "${OLD_WORKER:-}" ]; then
		resume_queue "$OLD_WORKER" || log "Warning: the Deployment Backend queue remained paused."
	fi
	write_status failed "Core Deployment Stack deployment failed" false "$1"
	log "FAILED: $1"
	exit 1
}
env_value() { # env_value FILE NAME
	[ -f "$1" ] || return 0
	sed -n "s/^$2=//p" "$1" | tail -n 1 | tr -d '\r'
}
compose_backend() {
	local env_file="$1" compose_file="$2"
	shift 2
	docker compose --project-directory "$ROOT" --env-file "$env_file" -p deployment-backend -f "$compose_file" "$@"
}
compose_deployer() {
	local env_file="$1" compose_file="$2"
	shift 2
	docker compose --project-directory "$DEPLOYER_ROOT" --env-file "$env_file" -p dashboard-deployer -f "$compose_file" "$@"
}
healthy_backend() { # REVISION [FINGERPRINT]
	local body
	body="$(curl -fsS --max-time 5 "http://127.0.0.1:$PORT/health" 2>/dev/null)" || return 1
	printf '%s' "$body" | grep -q "\"revision\":\"$1\"" || return 1
	if [ -n "${2:-}" ] && [ "$2" != "unknown" ]; then
		printf '%s' "$body" | grep -q "\"fingerprint\":\"$2\"" || return 1
	fi
}
wait_backend() { # REVISION FINGERPRINT SECONDS
	local deadline=$(($(date +%s) + $3))
	until healthy_backend "$1" "$2"; do
		[ "$(date +%s)" -lt "$deadline" ] || return 1
		sleep "$POLL_SECONDS"
	done
}
healthy_deployer() { # COMMIT
	local body
	body="$(docker exec "$DEPLOYER_CONTAINER" curl -fsS http://127.0.0.1:3000/api/health 2>/dev/null)" || return 1
	printf '%s' "$body" | grep -q "\"deployer_commit\":\"$1\"" || return 1
}
wait_deployer() { # COMMIT SECONDS
	local deadline=$(($(date +%s) + $2))
	until healthy_deployer "$1"; do
		[ "$(date +%s)" -lt "$deadline" ] || return 1
		sleep "$POLL_SECONDS"
	done
}
wait_for_quiescence() { # WORKER_IMAGE
	local deadline=$(($(date +%s) + QUIESCE_SECONDS))
	while true; do
		if operator "$1" upgrade-check >/dev/null 2>&1; then return 0; fi
		if [ "$(date +%s)" -ge "$deadline" ]; then return 1; fi
		log "Waiting for active deployment jobs and maintenance to finish"
		sleep "$POLL_SECONDS"
	done
}
roll_back() { # REASON
	local reason="$1" restored="The previous Core Deployment Stack was restored."
	log "Rolling back after: $reason"
	if [ -f "$ROOT/previous-stack/.env" ] && [ -f "$ROOT/previous-stack/compose.yml" ]; then
		cp -f "$ROOT/previous-stack/.env" "$ROOT/.env"
		cp -f "$ROOT/previous-stack/compose.yml" "$ROOT/compose.yml"
		if ! compose_backend "$ROOT/.env" "$ROOT/compose.yml" up -d --remove-orphans >/dev/null 2>&1; then
			restored="The previous Deployment Backend containers could not be started."
		elif [ -n "$OLD_REVISION" ] && ! wait_backend "$OLD_REVISION" "$OLD_FINGERPRINT" "$HEALTH_SECONDS"; then
			restored="The previous Deployment Backend $OLD_REVISION did not come back healthy."
		fi
	else
		restored="The previous Deployment Backend files were not available to restore."
	fi
	if [ -f "$DEPLOYER_ROOT/previous-stack/.env" ] && [ -f "$DEPLOYER_ROOT/previous-stack/docker-compose.prod.yml" ]; then
		cp -f "$DEPLOYER_ROOT/previous-stack/.env" "$DEPLOYER_ROOT/.env"
		cp -f "$DEPLOYER_ROOT/previous-stack/docker-compose.prod.yml" "$DEPLOYER_ROOT/docker-compose.prod.yml"
		if ! compose_deployer "$DEPLOYER_ROOT/.env" "$DEPLOYER_ROOT/docker-compose.prod.yml" up -d --remove-orphans >/dev/null 2>&1; then
			restored="$restored The previous Deployment Dashboard fallback could not be started."
		elif [ -n "$OLD_DEPLOYER_COMMIT" ] && ! wait_deployer "$OLD_DEPLOYER_COMMIT" "$HEALTH_SECONDS"; then
			restored="$restored The previous Deployment Dashboard fallback did not report $OLD_DEPLOYER_COMMIT."
		fi
	fi
	if [ "$PAUSED" = "1" ]; then
		resume_queue "${OLD_WORKER:-$NEW_WORKER}" || restored="$restored The Deployment Backend queue remained paused."
	fi
	write_status failed "Core Deployment Stack deployment failed; $restored" false "$reason. $restored"
	log "FAILED: $reason. $restored"
	exit 1
}

BACKEND_INCOMING="$ROOT/incoming"
DEPLOYER_INCOMING="$DEPLOYER_ROOT/incoming"
write_status running "Staging Core Deployment Stack $PINNED" false
for file in "$BACKEND_INCOMING/compose.yml" "$BACKEND_INCOMING/.env" \
	"$DEPLOYER_INCOMING/docker-compose.prod.yml" "$DEPLOYER_INCOMING/.env"; do
	[ -f "$file" ] || fail_before_swap "Pinned Core Deployment Stack file is missing: $file"
done

OLD_REVISION="$(env_value "$ROOT/.env" DEPLOYMENT_BACKEND_REVISION)"
OLD_FINGERPRINT="$(env_value "$ROOT/.env" DEPLOYMENT_BACKEND_FINGERPRINT)"
OLD_DEPLOYER_COMMIT="$(env_value "$DEPLOYER_ROOT/.env" FACTORY_RELEASE_COMMIT)"
[ -n "$OLD_DEPLOYER_COMMIT" ] || OLD_DEPLOYER_COMMIT="$(env_value "$DEPLOYER_ROOT/.env" NEXT_PUBLIC_DASHBOARD_COMMIT)"
OLD_WORKER="$(env_value "$ROOT/.env" DEPLOYMENT_BACKEND_WORKER_IMAGE)"
NEW_WORKER="$(env_value "$BACKEND_INCOMING/.env" DEPLOYMENT_BACKEND_WORKER_IMAGE)"
NEW_FINGERPRINT="$(env_value "$BACKEND_INCOMING/.env" DEPLOYMENT_BACKEND_FINGERPRINT)"
[ -n "$NEW_WORKER" ] || fail_before_swap "The staged Deployment Backend environment names no worker image."

log "Validating and pulling pinned Core Deployment Stack images for $PINNED"
compose_backend "$BACKEND_INCOMING/.env" "$BACKEND_INCOMING/compose.yml" config >/dev/null ||
	fail_before_swap "The pinned Deployment Backend compose file is not valid."
compose_deployer "$DEPLOYER_INCOMING/.env" "$DEPLOYER_INCOMING/docker-compose.prod.yml" config >/dev/null ||
	fail_before_swap "The pinned Deployment Dashboard compose file is not valid."
compose_backend "$BACKEND_INCOMING/.env" "$BACKEND_INCOMING/compose.yml" pull >/dev/null ||
	fail_before_swap "The pinned Deployment Backend images could not be pulled."
compose_deployer "$DEPLOYER_INCOMING/.env" "$DEPLOYER_INCOMING/docker-compose.prod.yml" pull >/dev/null ||
	fail_before_swap "The pinned Deployment Dashboard image could not be pulled."
log "Pausing new deployment jobs and waiting for the queue to become quiescent"
operator "${OLD_WORKER:-$NEW_WORKER}" pause >/dev/null 2>&1 ||
	fail_before_swap "The deployment queue could not be paused."
PAUSED=1
wait_for_quiescence "${OLD_WORKER:-$NEW_WORKER}" ||
	fail_before_swap "Deployment jobs stayed active for ${QUIESCE_SECONDS} seconds."

mkdir -p "$ROOT/previous-stack" "$DEPLOYER_ROOT/previous-stack"
[ -f "$ROOT/.env" ] && cp -f "$ROOT/.env" "$ROOT/previous-stack/.env"
[ -f "$ROOT/compose.yml" ] && cp -f "$ROOT/compose.yml" "$ROOT/previous-stack/compose.yml"
[ -f "$DEPLOYER_ROOT/.env" ] && cp -f "$DEPLOYER_ROOT/.env" "$DEPLOYER_ROOT/previous-stack/.env"
[ -f "$DEPLOYER_ROOT/docker-compose.prod.yml" ] &&
	cp -f "$DEPLOYER_ROOT/docker-compose.prod.yml" "$DEPLOYER_ROOT/previous-stack/docker-compose.prod.yml"

write_status running "Installing Deployment Backend $PINNED" false
mv -f "$BACKEND_INCOMING/.env" "$ROOT/.env"
mv -f "$BACKEND_INCOMING/compose.yml" "$ROOT/compose.yml"
compose_backend "$ROOT/.env" "$ROOT/compose.yml" up -d --remove-orphans >/dev/null ||
	roll_back "The pinned Deployment Backend containers could not be started."
wait_backend "$PINNED" "$NEW_FINGERPRINT" "$HEALTH_SECONDS" ||
	roll_back "The pinned Deployment Backend did not report $PINNED"

write_status running "Installing Deployment Dashboard $PINNED" false
mv -f "$DEPLOYER_INCOMING/.env" "$DEPLOYER_ROOT/.env"
mv -f "$DEPLOYER_INCOMING/docker-compose.prod.yml" "$DEPLOYER_ROOT/docker-compose.prod.yml"
compose_deployer "$DEPLOYER_ROOT/.env" "$DEPLOYER_ROOT/docker-compose.prod.yml" up -d --remove-orphans >/dev/null ||
	roll_back "The pinned Deployment Dashboard fallback containers could not be started."
wait_deployer "$PINNED" "$HEALTH_SECONDS" ||
	roll_back "The pinned Deployment Dashboard fallback did not report $PINNED"

resume_queue "$NEW_WORKER" || roll_back "The Deployment Backend deployment queue could not be resumed."
write_status ready "Core Deployment Stack host is live at $PINNED" true
log "Core Deployment Stack host $PINNED is installed and verified."
