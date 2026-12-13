#!/usr/bin/env bash
# Non-root startup for an OpenShell Development Sandbox.
#
# OpenShell runs this file as the sandbox user (not root), so it only starts the
# user-owned parts of the factory environment: Workstation Context, repository
# checkout, and the T3 Code server. Root-owned services stay Modal-only.
set -euo pipefail

export HOME="${HOME:-/sandbox}"
STARTUP_LOG="$HOME/.factory-startup.log"
: >"$STARTUP_LOG"
export PATH="/sandbox/.opencode/bin:/usr/local/bin:/usr/local/sbin:/usr/bin:/usr/sbin:/bin:/sbin:$PATH"
export IS_SANDBOX="${IS_SANDBOX:-1}"
# The Git credential helper asks Factory for a short-lived installation token; never prompt on a TTY.
export GIT_TERMINAL_PROMPT=0
# OpenShell's non-root container cannot load an AppArmor profile, so let T3's browser run without Chrome's sandbox.
export T3CODE_SERVER_BROWSER_SANDBOX="${T3CODE_SERVER_BROWSER_SANDBOX:-0}"
# Keep Antigravity's self-updater from replacing the image's pinned CLI.
export AGY_CLI_DISABLE_AUTO_UPDATE=true

log() {
	printf 'factory: %s\n' "$*" >>"$STARTUP_LOG"
	printf 'factory: %s\n' "$*" >&2
}

write_context() {
	mkdir -p "$HOME/.config/software-factory"
	if [ -n "${WORKSTATION_CONTEXT_B64:-}" ] && command -v base64 >/dev/null 2>&1; then
		printf '%s' "$WORKSTATION_CONTEXT_B64" | base64 -d >"$HOME/.config/software-factory/workstation.json"
	fi
	if [ -n "${WORKSTATION_CONTEXT_MARKDOWN_B64:-}" ] && command -v base64 >/dev/null 2>&1; then
		printf '%s' "$WORKSTATION_CONTEXT_MARKDOWN_B64" | base64 -d >"$HOME/.config/software-factory/workstation.md"
	fi
	local context="$HOME/.config/software-factory/workstation.md"
	[ -f "$context" ] || return 0
	local block
	block="$(cat "$context")"
	for target in "$HOME/.config/opencode/AGENTS.md" "$HOME/.codex/AGENTS.md" "$HOME/.claude/CLAUDE.md"; do
		mkdir -p "$(dirname "$target")"
		touch "$target"
		if ! grep -q '^## Workstation Context' "$target" 2>/dev/null; then
			printf '\n%s\n' "$block" >>"$target"
		fi
	done
}

workspace_dir() {
	if [ -n "${GH_REPO:-}" ]; then
		printf '%s/%s\n' "$HOME" "${GH_REPO##*/}"
	else
		printf '%s/workspace\n' "$HOME"
	fi
}

checkout_repository() {
	local workspace
	workspace="$(workspace_dir)"
	mkdir -p "$workspace"
	[ -n "${GH_REPO:-}" ] || return 0
	[ -d "$workspace/.git" ] && return 0
	if [ -n "${GH_TOKEN:-}" ]; then
		mkdir -p "$HOME/.config/git"
		printf 'https://x-access-token:%s@github.com\n' "$GH_TOKEN" >"$HOME/.config/git/credentials"
		chmod 600 "$HOME/.config/git/credentials"
		git config --global credential.helper "store --file=$HOME/.config/git/credentials"
	fi
	local depth="--depth=50"
	[ "${FULL_CLONE:-0}" = "1" ] && depth=""
	log "cloning $GH_REPO"
	if ! git clone $depth --branch "${GITHUB_BRANCH:-main}" "https://github.com/${GH_REPO}.git" "$workspace"; then
		log "repository checkout failed"
		exit 1
	fi
}

apply_provider_plan() {
	[ -n "${FACTORY_PROVIDER_PLAN_B64:-}" ] || return 0
	if command -v factory-provider-setup >/dev/null 2>&1; then
		factory-provider-setup || return 1
	elif [ -f /usr/local/lib/factory/provider_setup.py ]; then
		python3 /usr/local/lib/factory/provider_setup.py || return 1
	else
		log "provider setup helper is missing from the image"
		return 1
	fi
}

wait_for_providers() {
	[ "${FACTORY_PROVIDER_STAGE:-0}" = "1" ] || return 0
	for _ in $(seq 1 120); do
		[ -f "$HOME/.factory-providers-ready" ] && return 0
		sleep 1
	done
	log "provider credential staging did not finish"
	return 1
}

load_provider_env() {
	[ -f "$HOME/.config/opencode/opencode.env" ] || return 0
	set -a
	# shellcheck source=/dev/null
	. "$HOME/.config/opencode/opencode.env"
	set +a
}

start_t3() {
	local workspace port base
	workspace="$(workspace_dir)"
	port="${T3_PORT:-3775}"
	base="$HOME/.t3"
	mkdir -p "$base"
	if [ -n "${T3_PUBLIC_URL:-}" ]; then
		printf '%s\n' "$T3_PUBLIC_URL" >"$base/public_url"
	fi
	[ -x /usr/local/bin/t3 ] || {
		log "T3 Code is not installed"
		return 0
	}
	nohup t3 serve --base-dir "$base" --host 0.0.0.0 --port "$port" --mode web "$workspace" \
		>"$base/serve.log" 2>&1 &
	for _ in $(seq 1 120); do
		if curl -fsS --max-time 2 "http://127.0.0.1:${port}/" >/dev/null 2>&1; then
			log "T3 Code is ready on port $port"
			printf '{"t3_port":%s,"workspace":"%s"}\n' "$port" "$workspace" >"$HOME/.factory-ready"
			return 0
		fi
		sleep 0.5
	done
	log "T3 Code did not become ready; see $base/serve.log"
}

write_context
apply_provider_plan || {
	log "provider setup failed; T3 Code will not start"
	exit 1
}
checkout_repository
wait_for_providers || exit 1
load_provider_env
start_t3
exec sleep infinity
