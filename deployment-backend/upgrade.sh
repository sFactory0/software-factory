#!/usr/bin/env bash
# Installs one Deployment Backend revision after a Deploy Factory Dashboard handoff (ADR 0215).
#
#   upgrade.sh <job-id> <pinned-commit> <previous-commit>
#
# Runs on the Factory Host, detached from the containers it replaces. The job has staged the pinned environment and
# compose file in incoming/. This script waits until nothing is running, pulls and checks the pinned images, installs
# them, verifies that the API reports the pinned revision, and completes the handoff. A failure after the swap restores
# the previous files and images, verifies the previous revision, and fails the job. When restoration fails too, claims
# stay paused until an operator checks the host and runs `modal-sandbox deployment handoff-clear`.
set -euo pipefail

ROOT="${DEPLOYMENT_BACKEND_ROOT:-/opt/deployment-backend}"
PORT="${DEPLOYMENT_BACKEND_PORT:-18001}"
QUIESCE_SECONDS="${DEPLOYMENT_BACKEND_QUIESCE_SECONDS:-1200}"
HEALTH_SECONDS="${DEPLOYMENT_BACKEND_HEALTH_SECONDS:-300}"
POLL_SECONDS="${DEPLOYMENT_BACKEND_POLL_SECONDS:-5}"

JOB="${1:?job id is required}"
PINNED="${2:?pinned commit is required}"
PREVIOUS="${3:?previous commit is required}"

cd "$ROOT"
OLD_WORKER=""
NEW_WORKER=""
NEW_FINGERPRINT=""

log() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"; }

env_value() { # env_value FILE NAME
  [ -f "$1" ] || return 0
  sed -n "s/^$2=//p" "$1" | tail -n 1
}

compose() { # compose ENV_FILE COMPOSE_FILE ARGS...
  local env_file="$1" compose_file="$2"
  shift 2
  docker compose --project-directory "$ROOT" --env-file "$env_file" -p deployment-backend -f "$compose_file" "$@"
}

operator() { # operator IMAGE ARGS...  runs one operator command against the shared state
  local image="$1"
  shift
  docker run --rm -e FACTORY_REVISION="$PINNED" -e FACTORY_ARTIFACT_FINGERPRINT="$NEW_FINGERPRINT" \
    -v "$ROOT/.data/state:/state" -v "$ROOT/.data/snapshots:/snapshots" --entrypoint python "$image" \
    -m sandbox.deployment_cli._operator "$@"
}

healthy_at() { # healthy_at REVISION FINGERPRINT
  local body
  body="$(curl -fsS --max-time 5 "http://127.0.0.1:$PORT/health" 2>/dev/null)" || return 1
  printf '%s' "$body" | grep -q "\"revision\":\"$1\"" || return 1
  if [ -n "${2:-}" ]; then
    printf '%s' "$body" | grep -q "\"fingerprint\":\"$2\"" || return 1
  fi
}

wait_for_revision() { # wait_for_revision REVISION SECONDS [FINGERPRINT]
  local deadline=$(( $(date +%s) + $2 ))
  until healthy_at "$1" "${3:-}"; do
    [ "$(date +%s)" -lt "$deadline" ] || return 1
    sleep "$POLL_SECONDS"
  done
}

wait_for_quiescence() {
  local deadline=$(( $(date +%s) + QUIESCE_SECONDS )) reason
  while true; do
    if reason="$(operator "$NEW_WORKER" handoff-quiescent 2>&1)"; then
      return 0
    fi
    if [ "$(date +%s)" -ge "$deadline" ]; then
      log "Not quiet after ${QUIESCE_SECONDS}s: $reason"
      return 1
    fi
    log "Waiting for the Factory Host to be quiet: $reason"
    sleep "$POLL_SECONDS"
  done
}

finish_failed() { # finish_failed REASON [keep-paused]
  log "Failing job $JOB: $1"
  if [ "${2:-}" = "keep-paused" ]; then
    operator "${OLD_WORKER:-$NEW_WORKER}" handoff-fail --keep-paused --reason "$1" \
      || log "The failure could not be recorded; claims stay paused until an operator clears the handoff."
  else
    operator "${OLD_WORKER:-$NEW_WORKER}" handoff-fail --reason "$1" \
      || log "The failure could not be recorded; run modal-sandbox deployment handoff-clear."
  fi
  exit 1
}

roll_back() { # roll_back REASON  (only after the swap)
  log "Restoring Deployment Backend $PREVIOUS after: $1"
  mv -f previous/.env .env
  mv -f previous/compose.yml compose.yml
  if ! compose .env compose.yml up -d --remove-orphans; then
    finish_failed "$1; the previous containers could not be started" keep-paused
  fi
  if ! wait_for_revision "$PREVIOUS" "$HEALTH_SECONDS"; then
    finish_failed "$1; the previous Deployment Backend $PREVIOUS did not come back healthy" keep-paused
  fi
  finish_failed "$1. The previous Deployment Backend $PREVIOUS was restored."
}

[ -f incoming/.env ] && [ -f incoming/compose.yml ] || finish_failed "The pinned Deployment Backend files were not staged."
OLD_WORKER="$(env_value .env DEPLOYMENT_BACKEND_WORKER_IMAGE)"
NEW_WORKER="$(env_value incoming/.env DEPLOYMENT_BACKEND_WORKER_IMAGE)"
NEW_FINGERPRINT="$(env_value incoming/.env DEPLOYMENT_BACKEND_FINGERPRINT)"
[ -n "$OLD_WORKER" ] && [ -n "$NEW_WORKER" ] || finish_failed "The staged environment names no worker image."

if ! compose incoming/.env incoming/compose.yml config >/dev/null; then
  finish_failed "The pinned compose file is not valid"
fi
if ! compose incoming/.env incoming/compose.yml pull; then
  finish_failed "The pinned Deployment Backend images could not be pulled"
fi
if ! wait_for_quiescence; then
  finish_failed "The Factory Host stayed busy for ${QUIESCE_SECONDS} seconds"
fi

log "Installing Deployment Backend $PINNED (was $PREVIOUS)"
mkdir -p previous
if [ -f .env ]; then cp -f .env previous/.env; fi
if [ -f compose.yml ]; then cp -f compose.yml previous/compose.yml; fi
mv -f incoming/.env .env
mv -f incoming/compose.yml compose.yml

if ! compose .env compose.yml up -d --remove-orphans; then
  roll_back "The pinned containers could not be started"
fi
if ! wait_for_revision "$PINNED" "$HEALTH_SECONDS" "$NEW_FINGERPRINT"; then
  roll_back "The pinned Deployment Backend did not report $PINNED"
fi
if ! operator "$NEW_WORKER" handoff-complete --job "$JOB" --commit "$PINNED" --fingerprint "$NEW_FINGERPRINT" >/dev/null; then
  roll_back "The handoff could not be completed"
fi
log "Deployment Backend $PINNED is installed; the waiting job now runs under it."
