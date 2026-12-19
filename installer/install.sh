#!/usr/bin/env bash
# Software Factory: one-command Local Factory installer and launcher for Linux x86_64 (ADR 0131).
#
#   curl -fsSL https://raw.githubusercontent.com/YoungMahesh/software-factory/main/installer/install.sh | bash
#   software-factory install
#
# The Compose file is embedded so a piped install needs no second download. The checked-in copy
# installer/docker-compose.local.yml must stay identical (scripts/installer/installer.test.mjs checks it).
set -euo pipefail
IFS=$'\n\t'

if [[ -z ${BASH_VERSION:-} ]]; then
	printf 'software-factory: this installer needs bash 4 or newer.\n' >&2
	exit 1
fi
if ((BASH_VERSINFO[0] < 4)); then
	printf 'software-factory: bash 4 or newer is required (found %s).\n' "$BASH_VERSION" >&2
	exit 1
fi

INSTALLER_VERSION="1.0.0"
COMPOSE_PROJECT="software-factory"
DEFAULT_INSTALLER_URL="https://raw.githubusercontent.com/YoungMahesh/software-factory/main/installer/install.sh"

APP_DIR="${FACTORY_APP_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/software-factory}"
DATA_DIR="${FACTORY_DATA_DIR:-$HOME/.software-factory}"
BIN_DIR="${XDG_BIN_HOME:-$HOME/.local/bin}"
ENV_FILE="$APP_DIR/.env"
COMPOSE_FILE="$APP_DIR/docker-compose.yml"
LOGIN_FILE="$DATA_DIR/login.env"
STATE_DIR="$DATA_DIR/data"
AUTOMATIONS_MARKER="$APP_DIR/automations.enabled"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
UNIT_FILE="$UNIT_DIR/software-factory.service"

DASHBOARD_PORT="${FACTORY_DASHBOARD_PORT:-3000}"
BACKEND_PORT="${FACTORY_BACKEND_PORT:-8000}"
VERSION="${FACTORY_VERSION:-latest}"
BACKEND_IMAGE="${FACTORY_BACKEND_IMAGE:-}"
WEB_IMAGE="${DASHBOARD_WEB_IMAGE:-}"
AUTOMATION_IMAGE="${FACTORY_AUTOMATION_WORKER_IMAGE:-}"

LOGIN_USER=""
LOGIN_PASSWORD=""
NO_OPEN=0
DAEMON_CHECK=1

# resolve_config fills the effective settings: environment, then the installed .env, then defaults.
# It lets a re-run keep an upgraded tag, a moved port, and explicit image overrides.
resolve_config() {
	DASHBOARD_PORT="${FACTORY_DASHBOARD_PORT:-}"
	BACKEND_PORT="${FACTORY_BACKEND_PORT:-}"
	VERSION="${FACTORY_VERSION:-}"
	BACKEND_IMAGE="${FACTORY_BACKEND_IMAGE:-}"
	WEB_IMAGE="${DASHBOARD_WEB_IMAGE:-}"
	AUTOMATION_IMAGE="${FACTORY_AUTOMATION_WORKER_IMAGE:-}"
	if [[ -f $ENV_FILE ]]; then
		if [[ -z $DASHBOARD_PORT ]]; then DASHBOARD_PORT=$(env_get "$ENV_FILE" FACTORY_DASHBOARD_PORT || true); fi
		if [[ -z $BACKEND_PORT ]]; then BACKEND_PORT=$(env_get "$ENV_FILE" FACTORY_BACKEND_PORT || true); fi
		if [[ -z $VERSION ]]; then VERSION=$(env_get "$ENV_FILE" FACTORY_VERSION || true); fi
		if [[ -z $BACKEND_IMAGE ]]; then BACKEND_IMAGE=$(env_get "$ENV_FILE" FACTORY_BACKEND_IMAGE || true); fi
		if [[ -z $WEB_IMAGE ]]; then WEB_IMAGE=$(env_get "$ENV_FILE" DASHBOARD_WEB_IMAGE || true); fi
		if [[ -z $AUTOMATION_IMAGE ]]; then AUTOMATION_IMAGE=$(env_get "$ENV_FILE" FACTORY_AUTOMATION_WORKER_IMAGE || true); fi
	fi
	DASHBOARD_PORT="${DASHBOARD_PORT:-3000}"
	BACKEND_PORT="${BACKEND_PORT:-8000}"
	VERSION="${VERSION:-latest}"
}

info() { printf '%s\n' "$*"; }
warn() { printf 'software-factory: %s\n' "$*" >&2; }
die() {
	printf 'software-factory: %s\n' "$*" >&2
	exit 1
}

require_platform() {
	local os arch
	os=$(uname -s 2>/dev/null || printf 'unknown')
	arch=$(uname -m 2>/dev/null || printf 'unknown')
	if [[ $os != Linux ]]; then
		die "This installer supports Linux x86_64 only (found ${os} ${arch}). macOS and Windows are not supported."
	fi
	case $arch in
	x86_64 | amd64) info "Platform: Linux ${arch}" ;;
	*) die "This installer supports Linux x86_64 only (found ${os} ${arch})." ;;
	esac
}

require_absolute() {
	case $2 in
	/*) ;;
	*) die "$1 must be an absolute path (got '$2')." ;;
	esac
}

validate_paths() {
	require_absolute FACTORY_APP_DIR "$APP_DIR"
	require_absolute FACTORY_DATA_DIR "$DATA_DIR"
	require_absolute XDG_BIN_HOME "$BIN_DIR"
	if [[ $APP_DIR == "$HOME" || $DATA_DIR == "$HOME" ]]; then
		die "Refusing to use your home directory as the app or data directory."
	fi
}

normalize_port() {
	local name=$1 value=$2 label=$3 digits
	[[ $value =~ ^[0-9]{1,5}$ ]] || die "${label} must be a TCP port between 1 and 65535 (got '${value}')."
	digits=$((10#$value))
	((digits >= 1 && digits <= 65535)) || die "${label} must be a TCP port between 1 and 65535 (got '${value}')."
	printf -v "$name" '%d' "$digits"
}

validate_ports() {
	normalize_port DASHBOARD_PORT "$DASHBOARD_PORT" FACTORY_DASHBOARD_PORT
	normalize_port BACKEND_PORT "$BACKEND_PORT" FACTORY_BACKEND_PORT
	if [[ $DASHBOARD_PORT == "$BACKEND_PORT" ]]; then
		die "FACTORY_DASHBOARD_PORT and FACTORY_BACKEND_PORT must differ (both are ${DASHBOARD_PORT})."
	fi
}

validate_version() {
	[[ $VERSION =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$ ]] ||
		die "FACTORY_VERSION must be an image tag such as 'latest' or 'v1.2.3' (got '${VERSION}')."
}

validate_image() {
	local label=$1 value=$2
	[[ -z $value ]] && return 0
	[[ $value =~ ^[A-Za-z0-9][A-Za-z0-9._/:@-]*$ ]] ||
		die "${label} is not a valid image reference (got '${value}')."
}

ensure_dirs() {
	(umask 077 && mkdir -p -- "$APP_DIR" "$DATA_DIR" "$STATE_DIR")
	chmod 0700 -- "$APP_DIR" "$DATA_DIR" "$STATE_DIR" 2>/dev/null || warn "Could not set mode 0700 on $APP_DIR or $DATA_DIR; check ownership."
}

write_file_atomic() {
	local target=$1 mode=$2 tmp
	tmp=$(mktemp -- "${target}.tmp.XXXXXX")
	cat >"$tmp"
	chmod "$mode" -- "$tmp"
	mv -f -- "$tmp" "$target"
}

env_get() {
	local file=$1 key=$2
	[[ -f $file ]] || return 1
	awk -v key="$key" '
    index($0, key "=") == 1 { value = $0; sub(/^[^=]*=/, "", value); print value; found = 1; exit }
    END { exit(found ? 0 : 1) }
  ' "$file"
}

env_update() {
	local file=$1 key=$2 value=$3 tmp
	tmp=$(mktemp -- "${file}.tmp.XXXXXX")
	if [[ -f $file ]]; then
		awk -v key="$key" 'index($0, key "=") == 1 { next } { print }' "$file" >"$tmp"
	fi
	printf '%s=%s\n' "$key" "$value" >>"$tmp"
	chmod 0600 -- "$tmp"
	mv -f -- "$tmp" "$file"
}

env_unset() {
	local file=$1 key=$2 tmp
	[[ -f $file ]] || return 0
	tmp=$(mktemp -- "${file}.tmp.XXXXXX")
	awk -v key="$key" 'index($0, key "=") == 1 { next } { print }' "$file" >"$tmp"
	chmod 0600 -- "$tmp"
	mv -f -- "$tmp" "$file"
}

generate_password() {
	local hex
	hex=$(od -An -N 32 -tx1 /dev/urandom | tr -d '[:space:]')
	if [[ ${#hex} -lt 24 ]]; then
		die "Could not read random bytes from /dev/urandom to generate the dashboard password."
	fi
	printf '%s' "${hex:0:24}"
}

ensure_login() {
	if [[ -f $LOGIN_FILE ]]; then
		LOGIN_USER=$(env_get "$LOGIN_FILE" WEB_UI_USERNAME || true)
		LOGIN_PASSWORD=$(env_get "$LOGIN_FILE" WEB_UI_PASSWORD || true)
		if [[ -z $LOGIN_USER || -z $LOGIN_PASSWORD ]]; then
			die "$LOGIN_FILE is invalid. Delete it to generate a new login."
		fi
		chmod 0600 -- "$LOGIN_FILE" 2>/dev/null || true
	else
		LOGIN_USER="operator"
		LOGIN_PASSWORD=$(generate_password)
		printf 'WEB_UI_USERNAME=%s\nWEB_UI_PASSWORD=%s\n' "$LOGIN_USER" "$LOGIN_PASSWORD" |
			write_file_atomic "$LOGIN_FILE" 0600
	fi
	if [[ -n ${WEB_UI_USERNAME:-} && -n ${WEB_UI_PASSWORD:-} ]]; then
		LOGIN_USER=$WEB_UI_USERNAME
		LOGIN_PASSWORD=$WEB_UI_PASSWORD
	elif [[ -n ${WEB_UI_USERNAME:-} || -n ${WEB_UI_PASSWORD:-} ]]; then
		warn "Set both WEB_UI_USERNAME and WEB_UI_PASSWORD to override the saved login; using the saved login."
	fi
}

write_env() {
	local tunnel_token="" public_url=""
	if [[ -f $ENV_FILE ]]; then
		tunnel_token=$(env_get "$ENV_FILE" CLOUDFLARE_TUNNEL_TOKEN || true)
		public_url=$(env_get "$ENV_FILE" FACTORY_PUBLIC_URL || true)
	fi
	{
		printf '# Software Factory Local Factory environment. Managed by install.sh; mode 0600.\n'
		printf 'FACTORY_DATA_DIR=%s\n' "$DATA_DIR"
		printf 'FACTORY_VERSION=%s\n' "$VERSION"
		printf 'FACTORY_BACKEND_PORT=%s\n' "$BACKEND_PORT"
		printf 'FACTORY_DASHBOARD_PORT=%s\n' "$DASHBOARD_PORT"
		printf 'WEB_UI_USERNAME=%s\n' "$LOGIN_USER"
		printf 'WEB_UI_PASSWORD=%s\n' "$LOGIN_PASSWORD"
		[[ -n $BACKEND_IMAGE ]] && printf 'FACTORY_BACKEND_IMAGE=%s\n' "$BACKEND_IMAGE"
		[[ -n $WEB_IMAGE ]] && printf 'DASHBOARD_WEB_IMAGE=%s\n' "$WEB_IMAGE"
		[[ -n $AUTOMATION_IMAGE ]] && printf 'FACTORY_AUTOMATION_WORKER_IMAGE=%s\n' "$AUTOMATION_IMAGE"
		[[ -n $public_url ]] && printf 'FACTORY_PUBLIC_URL=%s\n' "$public_url"
		[[ -n $tunnel_token ]] && printf 'CLOUDFLARE_TUNNEL_TOKEN=%s\n' "$tunnel_token"
		:
	} | write_file_atomic "$ENV_FILE" 0600
}

write_compose() {
	write_file_atomic "$COMPOSE_FILE" 0644 <<'COMPOSE_YAML'
# Local Factory Compose file. installer/install.sh embeds this exact file, so keep the two copies
# identical (scripts/installer/installer.test.mjs compares them). Run it from the app directory,
# which holds the installer-managed .env (mode 0600).
name: software-factory

services:
  factory-backend:
    # ADR 0131: the Local Factory backend serves the dashboard on loopback only.
    image: ${FACTORY_BACKEND_IMAGE:-ghcr.io/youngmahesh/software-factory-factory-backend:${FACTORY_VERSION:-latest}}
    restart: unless-stopped
    env_file:
      - .env
    environment:
      FACTORY_BACKEND_LOCAL: "1"
      FACTORY_LOCAL_FACTORY: "1"
      FACTORY_MAINTENANCE_TRACKING: "1"
      FACTORY_DATA_DIR: /app/.data
      FACTORY_STATE_DIR: /app/.data
      FACTORY_STATE_DB_PATH: /app/.data/factory.db
      FACTORY_BACKEND_HOST: 0.0.0.0
      FACTORY_BACKEND_PORT: "8000"
      # Empty unless `tunnel set` saved a public origin; see the tunnel service below.
      FACTORY_PUBLIC_URL: ${FACTORY_PUBLIC_URL:-}
    ports:
      - "127.0.0.1:${FACTORY_BACKEND_PORT:-8000}:8000"
    volumes:
      - "${FACTORY_DATA_DIR:?set FACTORY_DATA_DIR in .env}/data:/app/.data"
    healthcheck:
      test: ["CMD", "curl", "-fsS", "http://127.0.0.1:8000/health"]
      interval: 10s
      timeout: 5s
      retries: 5
      start_period: 15s

  web:
    # The dashboard BFF reaches the backend over the Compose network, never through a published port.
    image: ${DASHBOARD_WEB_IMAGE:-ghcr.io/youngmahesh/software-factory-dashboard-web:${FACTORY_VERSION:-latest}}
    restart: unless-stopped
    env_file:
      - .env
    environment:
      NODE_ENV: production
      PORT: "3000"
      HOSTNAME: 0.0.0.0
      SANDBOX_CONTROL_PLANE_URL: http://factory-backend:8000
    ports:
      - "127.0.0.1:${FACTORY_DASHBOARD_PORT:-3000}:3000"
    depends_on:
      factory-backend:
        condition: service_healthy
    healthcheck:
      test: ["CMD", "curl", "-fsS", "http://127.0.0.1:3000/api/health"]
      interval: 10s
      timeout: 5s
      retries: 5
      start_period: 15s

  tunnel:
    # Optional Cloudflare Tunnel, started by `software-factory tunnel set`. The tunnel's public
    # hostname ingress must point at http://factory-backend:8000, not at the dashboard: Trusted
    # Devices fetch the Factory Host access bundle from the backend (ADR 0186, decision 8).
    image: cloudflare/cloudflared:latest
    profiles: ["tunnel"]
    restart: unless-stopped
    command: tunnel --no-autoupdate run --token ${CLOUDFLARE_TUNNEL_TOKEN:-}

  automation-worker:
    # Optional automation worker, started by `software-factory automations enable`.
    image: ${FACTORY_AUTOMATION_WORKER_IMAGE:-ghcr.io/youngmahesh/software-factory-automation-worker:${FACTORY_VERSION:-latest}}
    profiles: ["automations"]
    restart: unless-stopped
    env_file:
      - .env
    environment:
      FACTORY_DATA_DIR: /app/.data
      FACTORY_STATE_DIR: /app/.data
      FACTORY_STATE_DB_PATH: /app/.data/factory.db
      FACTORY_AUTOMATION_DOCKER_WORKER: "1"
      FACTORY_AUTOMATION_HOST_STATE_DIR: ${FACTORY_DATA_DIR:?set FACTORY_DATA_DIR in .env}/data
    volumes:
      - "${FACTORY_DATA_DIR:?set FACTORY_DATA_DIR in .env}/data:/app/.data"
      # Docker access is root-equivalent; the worker is the only service that gets it.
      - /var/run/docker.sock:/var/run/docker.sock
    depends_on:
      factory-backend:
        condition: service_healthy
    healthcheck:
      test: ["CMD", "python", "-c", "import os, pathlib, sys, time; p = pathlib.Path(os.environ.get('FACTORY_STATE_DIR', '/app/.data')) / 'automation-worker.heartbeat'; sys.exit(0 if p.exists() and time.time() - p.stat().st_mtime < 60 else 1)"]
      interval: 15s
      timeout: 5s
      retries: 4
      start_period: 20s
COMPOSE_YAML
}

install_self() {
	local target="$APP_DIR/install.sh" source="" url tmp
	source="${BASH_SOURCE[0]:-}"
	if [[ -n $source && -f $source && -r $source ]]; then
		source=$(readlink -f -- "$source" 2>/dev/null || printf '%s' "$source")
	fi
	if [[ ! -f $source || ! -r $source ]]; then
		source=""
	fi
	if [[ -n $source && $source != "$target" ]]; then
		install -m 0755 -- "$source" "$target"
		return 0
	fi
	if [[ -f $target ]]; then
		chmod 0755 -- "$target"
		return 0
	fi
	# Piped from curl: stdin is the script, so save the canonical copy for later subcommands.
	url="${FACTORY_INSTALLER_URL:-$DEFAULT_INSTALLER_URL}"
	tmp=$(mktemp -- "${target}.tmp.XXXXXX")
	if command -v curl >/dev/null 2>&1 && curl -fsSL --max-time 60 -- "$url" -o "$tmp" && [[ -s $tmp ]]; then
		chmod 0755 -- "$tmp"
		mv -f -- "$tmp" "$target"
	else
		rm -f -- "$tmp"
		warn "Could not save the installer to $target. Re-run it from a checkout or set FACTORY_INSTALLER_URL to keep later commands available."
	fi
	return 0
}

link_command() {
	local link="$BIN_DIR/software-factory"
	[[ -x $APP_DIR/install.sh ]] || return 0
	(umask 077 && mkdir -p -- "$BIN_DIR")
	ln -sfn -- "$APP_DIR/install.sh" "$link"
	case ":$PATH:" in
	*":$BIN_DIR:"*) ;;
	*) warn "Add $BIN_DIR to PATH to run 'software-factory' from any directory." ;;
	esac
	return 0
}

prepare_files() {
	ensure_dirs
	ensure_login
	write_env
	write_compose
}

compose() {
	(
		cd -- "$APP_DIR"
		docker compose --project-name "$COMPOSE_PROJECT" --env-file "$ENV_FILE" -f "$COMPOSE_FILE" "$@"
	)
}

require_installed() {
	if [[ ! -f $ENV_FILE || ! -f $COMPOSE_FILE ]]; then
		die "Software Factory is not installed in $APP_DIR. Run 'software-factory install' first."
	fi
}

require_docker() {
	if ! command -v docker >/dev/null 2>&1; then
		die "Docker Engine is required but 'docker' is not on PATH. Install Docker Engine (https://docs.docker.com/engine/install/) and re-run."
	fi
	if ! docker compose version >/dev/null 2>&1; then
		die "The Docker Compose v2 plugin is required ('docker compose version' failed). Install the docker-compose-plugin package (or Docker Desktop) and re-run."
	fi
	if ((DAEMON_CHECK)); then
		if ! docker info >/dev/null 2>&1; then
			die "Cannot reach the Docker daemon ('docker info' failed). Start Docker (sudo systemctl start docker) and check that this user may use /var/run/docker.sock."
		fi
	fi
}

require_curl() {
	command -v curl >/dev/null 2>&1 || die "curl is required to check dashboard health. Install curl and re-run."
}

wait_for_health() {
	local url=$1 timeout=$2 label=$3 waited=0
	while ((waited < timeout)); do
		if curl -fsS --max-time 5 -- "$url" >/dev/null 2>&1; then
			return 0
		fi
		sleep 3
		waited=$((waited + 3))
		if ((waited % 30 == 0)); then
			info "Waiting for ${label} (${waited}s)..."
		fi
	done
	return 1
}

dashboard_url() { printf 'http://127.0.0.1:%s' "$DASHBOARD_PORT"; }
backend_url() { printf 'http://127.0.0.1:%s' "$BACKEND_PORT"; }
setup_url() { printf 'http://127.0.0.1:%s/setup' "$DASHBOARD_PORT"; }

open_url() {
	local url=$1
	if ((NO_OPEN)) || [[ ${FACTORY_NO_OPEN:-0} == 1 ]]; then
		info "Open ${url} to finish setup."
		return 0
	fi
	if [[ -z ${DISPLAY:-} && -z ${WAYLAND_DISPLAY:-} ]]; then
		info "No graphical session detected; open ${url} in a browser."
		return 0
	fi
	if ! command -v xdg-open >/dev/null 2>&1; then
		info "xdg-open is not installed; open ${url} in a browser."
		return 0
	fi
	info "Opening ${url}"
	xdg-open "$url" >/dev/null 2>&1 &
	return 0
}

tunnel_configured() {
	[[ -f $ENV_FILE ]] || return 1
	[[ -n $(env_get "$ENV_FILE" CLOUDFLARE_TUNNEL_TOKEN || true) ]]
}

automations_enabled() { [[ -f $AUTOMATIONS_MARKER ]]; }

start_stack() {
	compose up -d
	if tunnel_configured; then
		compose --profile tunnel up -d tunnel || warn "The tunnel container did not start; check 'software-factory logs tunnel'."
	fi
	if automations_enabled; then
		compose --profile automations up -d automation-worker || warn "The automation worker did not start; check 'software-factory logs automation-worker'."
	fi
}

stop_stack() {
	compose --profile tunnel --profile automations down --remove-orphans
}

print_install_banner() {
	printf '\nSoftware Factory is running\n'
	printf '  Dashboard  %s\n' "$(dashboard_url)"
	printf '  Setup      %s\n' "$(setup_url)"
	printf '  Backend    %s  (loopback only)\n' "$(backend_url)"
	printf '  Login      %s / %s\n' "$LOGIN_USER" "$LOGIN_PASSWORD"
	printf '  App        %s\n' "$APP_DIR"
	printf '  Data       %s  (state in %s)\n' "$DATA_DIR" "$STATE_DIR"
	printf '\n'
}

cmd_install() {
	local dry_run=0 start_at_login=0 skip_pull="${FACTORY_SKIP_PULL:-0}"
	while (($# > 0)); do
		case $1 in
		--dry-run) dry_run=1 ;;
		--no-open) NO_OPEN=1 ;;
		--skip-pull) skip_pull=1 ;;
		--start-at-login) start_at_login=1 ;;
		-h | --help)
			cmd_help
			return 0
			;;
		--) shift && break ;;
		*) die "Unknown install option '$1'. Run 'software-factory help'." ;;
		esac
		shift
	done

	require_platform
	validate_paths
	resolve_config
	validate_ports
	validate_version
	validate_image FACTORY_BACKEND_IMAGE "$BACKEND_IMAGE"
	validate_image DASHBOARD_WEB_IMAGE "$WEB_IMAGE"
	validate_image FACTORY_AUTOMATION_WORKER_IMAGE "$AUTOMATION_IMAGE"

	info "Software Factory installer ${INSTALLER_VERSION}"
	info "App dir:     ${APP_DIR}"
	info "Data dir:    ${DATA_DIR}"
	info "Env file:    ${ENV_FILE}"
	info "Compose:     ${COMPOSE_FILE}"
	info "Dashboard:   $(dashboard_url)"
	info "Backend:     $(backend_url)"
	info "Image tag:   ${VERSION}"

	if ((dry_run)); then
		prepare_files
		printf 'Compose command: cd %q && docker compose --project-name %s --env-file %q -f %q up -d\n' \
			"$APP_DIR" "$COMPOSE_PROJECT" "$ENV_FILE" "$COMPOSE_FILE"
		info "Dry run: no Docker commands run, no images pulled, no containers started."
		return 0
	fi

	require_docker
	require_curl
	prepare_files
	install_self
	link_command

	if [[ $skip_pull == 1 ]]; then
		info "Skipping image pull; using local images (--skip-pull or FACTORY_SKIP_PULL=1)."
	else
		info "Pulling images for tag ${VERSION}..."
		if ! compose pull; then
			die "Could not pull the images. Check network access and GHCR access (docker login ghcr.io), then re-run."
		fi
	fi
	compose up -d

	if ! wait_for_health "$(dashboard_url)/api/health" 180 "the dashboard"; then
		compose ps >&2 || true
		die "The dashboard did not become healthy within 180 seconds. Inspect 'software-factory logs'."
	fi

	if ((start_at_login)); then
		if ! (cmd_autostart enable); then
			warn "The Local Factory is running, but autostart was not enabled."
		fi
	fi

	print_install_banner
	open_url "$(setup_url)"
}

cmd_start() {
	require_platform
	require_installed
	resolve_config
	validate_ports
	require_docker
	require_curl
	start_stack
	if ! wait_for_health "$(dashboard_url)/api/health" 180 "the dashboard"; then
		compose ps >&2 || true
		die "The dashboard did not become healthy within 180 seconds. Inspect 'software-factory logs'."
	fi
	info "Software Factory is running at $(dashboard_url)"
}

cmd_stop() {
	require_platform
	require_installed
	require_docker
	stop_stack
	info "Software Factory stopped. Data is kept in ${DATA_DIR}."
}

cmd_restart() {
	require_platform
	require_installed
	resolve_config
	validate_ports
	require_docker
	require_curl
	stop_stack
	start_stack
	if ! wait_for_health "$(dashboard_url)/api/health" 180 "the dashboard"; then
		compose ps >&2 || true
		die "The dashboard did not become healthy within 180 seconds. Inspect 'software-factory logs'."
	fi
	info "Software Factory restarted at $(dashboard_url)"
}

running_state() {
	local services=""
	if ! command -v docker >/dev/null 2>&1 || ! docker compose version >/dev/null 2>&1 || ! docker info >/dev/null 2>&1; then
		printf 'unknown (Docker unavailable)'
		return 0
	fi
	services=$(compose ps --status running --format '{{.Service}}' 2>/dev/null || true)
	case $'\n'"$services"$'\n' in
	*$'\n'factory-backend$'\n'*) printf 'running' ;;
	*) printf 'stopped' ;;
	esac
}

cmd_status() {
	require_platform
	if [[ ! -f $ENV_FILE ]]; then
		printf 'Software Factory is not installed in %s.\n' "$APP_DIR"
		return 1
	fi
	resolve_config
	local login_user login_pass tunnel_state autostart_state automations_state
	login_user=$(env_get "$ENV_FILE" WEB_UI_USERNAME || true)
	login_pass=$(env_get "$ENV_FILE" WEB_UI_PASSWORD || true)
	if tunnel_configured; then
		tunnel_state="configured (public URL: $(env_get "$ENV_FILE" FACTORY_PUBLIC_URL || printf 'not set'))"
	else
		tunnel_state="not configured"
	fi
	if [[ -f $UNIT_FILE ]]; then autostart_state="enabled"; else autostart_state="disabled"; fi
	if automations_enabled; then automations_state="enabled"; else automations_state="disabled"; fi

	printf 'Software Factory\n'
	printf '  Status      %s\n' "$(running_state)"
	printf '  Version     %s\n' "$VERSION"
	printf '  Dashboard   %s\n' "$(dashboard_url)"
	printf '  Setup       %s\n' "$(setup_url)"
	printf '  Backend     %s  (loopback only)\n' "$(backend_url)"
	if [[ -n $login_user && -n $login_pass ]]; then
		printf '  Login       %s / %s\n' "$login_user" "$login_pass"
	else
		printf '  Login       not recorded in %s\n' "$ENV_FILE"
	fi
	printf '  App         %s\n' "$APP_DIR"
	printf '  Data        %s  (state in %s)\n' "$DATA_DIR" "$STATE_DIR"
	printf '  Tunnel      %s\n' "$tunnel_state"
	printf '  Autostart   %s\n' "$autostart_state"
	printf '  Automations %s\n' "$automations_state"
	return 0
}

cmd_open() {
	while (($# > 0)); do
		case $1 in
		--no-open) NO_OPEN=1 ;;
		-h | --help)
			cmd_help
			return 0
			;;
		*) die "Unknown open option '$1'. Run 'software-factory help'." ;;
		esac
		shift
	done
	require_platform
	resolve_config
	validate_ports
	open_url "$(setup_url)"
}

cmd_logs() {
	require_platform
	require_installed
	require_docker
	if (($# > 0)); then
		compose logs --follow --tail=200 "$@"
	else
		compose logs --follow --tail=200
	fi
}

rollback_version() {
	local previous=$1
	env_update "$ENV_FILE" FACTORY_VERSION "$previous"
	VERSION=$previous
	if compose pull >/dev/null 2>&1 && compose up -d >/dev/null 2>&1; then
		if wait_for_health "$(dashboard_url)/api/health" 180 "the restored dashboard"; then
			warn "Restored version ${previous}."
		else
			warn "Version ${previous} was restored but the dashboard is not healthy; check 'software-factory logs'."
		fi
	else
		warn "Could not restore version ${previous} automatically. Run 'software-factory start' and check 'software-factory logs'."
	fi
}

cmd_upgrade() {
	local new_version="" previous
	while (($# > 0)); do
		case $1 in
		--version)
			(($# >= 2)) || die "upgrade --version needs a tag, for example '--version v1.2.3'."
			new_version=$2
			shift
			;;
		--version=*) new_version=${1#--version=} ;;
		-h | --help)
			cmd_help
			return 0
			;;
		*) die "Unknown upgrade option '$1'. Run 'software-factory help'." ;;
		esac
		shift
	done
	new_version="${new_version:-latest}"

	require_platform
	require_installed
	resolve_config
	validate_ports
	previous=$VERSION
	VERSION=$new_version
	validate_version
	require_docker
	require_curl

	if [[ -n $BACKEND_IMAGE || -n $WEB_IMAGE ]]; then
		warn "FACTORY_BACKEND_IMAGE or DASHBOARD_WEB_IMAGE is set in ${ENV_FILE}; only FACTORY_VERSION changes."
	fi

	info "Upgrading from ${previous} to ${new_version}..."
	env_update "$ENV_FILE" FACTORY_VERSION "$new_version"
	if ! compose pull; then
		rollback_version "$previous"
		die "Could not pull version ${new_version}; the previous version is still installed."
	fi
	if ! compose up -d; then
		rollback_version "$previous"
		die "Could not start version ${new_version}."
	fi
	if ! wait_for_health "$(dashboard_url)/api/health" 180 "the upgraded dashboard"; then
		compose ps >&2 || true
		rollback_version "$previous"
		die "Version ${new_version} did not become healthy within 180 seconds; the previous version was restored."
	fi

	info "Upgraded to ${new_version}. Dashboard: $(dashboard_url)"
	printf '  Login: %s\n' "$(env_get "$ENV_FILE" WEB_UI_USERNAME || printf 'operator')"
}

cmd_tunnel() {
	local action=${1:-status} token="" public_url=""
	if (($# > 0)); then shift; fi
	case $action in
	set)
		while (($# > 0)); do
			case $1 in
			--token)
				(($# >= 2)) || die "tunnel set --token needs a token value."
				token=$2
				shift
				;;
			--token=*) token=${1#--token=} ;;
			--public-url)
				(($# >= 2)) || die "tunnel set --public-url needs an https URL."
				public_url=$2
				shift
				;;
			--public-url=*) public_url=${1#--public-url=} ;;
			*) die "Unknown tunnel set option '$1'. Run 'software-factory help'." ;;
			esac
			shift
		done
		[[ -n $token ]] || die "tunnel set requires --token <token>."
		[[ -n $public_url ]] || die "tunnel set requires --public-url <https URL>."
		[[ $public_url =~ ^https://[^[:space:]]+$ ]] ||
			die "The tunnel public URL must start with https:// (got '${public_url}')."
		[[ $token =~ ^[^[:space:]]{8,4096}$ ]] ||
			die "The tunnel token must be one non-empty value without spaces."
		require_platform
		require_installed
		require_docker
		env_update "$ENV_FILE" CLOUDFLARE_TUNNEL_TOKEN "$token"
		env_update "$ENV_FILE" FACTORY_PUBLIC_URL "$public_url"
		info "Starting the Cloudflare tunnel..."
		compose --profile tunnel up -d --force-recreate tunnel
		info "Recreating the backend and dashboard so FACTORY_PUBLIC_URL takes effect..."
		compose up -d --force-recreate --no-deps factory-backend web
		info "Tunnel configured. Public hostname ingress must point at http://factory-backend:8000."
		;;
	clear)
		require_platform
		require_installed
		require_docker
		env_unset "$ENV_FILE" CLOUDFLARE_TUNNEL_TOKEN
		env_unset "$ENV_FILE" FACTORY_PUBLIC_URL
		compose --profile tunnel rm -sf tunnel >/dev/null 2>&1 || warn "Could not remove the tunnel container."
		info "Recreating the backend and dashboard without FACTORY_PUBLIC_URL..."
		compose up -d --force-recreate --no-deps factory-backend web
		info "Tunnel configuration removed."
		;;
	status)
		require_platform
		require_installed
		resolve_config
		if tunnel_configured; then
			info "Tunnel: configured (public URL: $(env_get "$ENV_FILE" FACTORY_PUBLIC_URL || printf 'not set'))"
		else
			info "Tunnel: not configured."
		fi
		;;
	*) die "Unknown tunnel action '${action}'. Use set, clear, or status." ;;
	esac
	return 0
}

systemd_user_ready() {
	command -v systemctl >/dev/null 2>&1 || return 1
	systemctl --user show-environment >/dev/null 2>&1
}

write_autostart_unit() {
	local docker_path user
	docker_path=$(command -v docker || true)
	[[ -n $docker_path ]] || die "Docker is not on PATH; cannot write the autostart unit."
	user=$(id -un 2>/dev/null || printf '%s' "${USER:-unknown}")
	(umask 077 && mkdir -p -- "$UNIT_DIR")
	{
		printf '[Unit]\n'
		printf 'Description=Software Factory Local Factory\n'
		printf 'Documentation=https://github.com/YoungMahesh/software-factory\n'
		printf 'After=network-online.target\n'
		printf 'Wants=network-online.target\n\n'
		printf '[Service]\n'
		printf 'Type=oneshot\n'
		printf 'RemainAfterExit=yes\n'
		printf 'WorkingDirectory=%s\n' "$APP_DIR"
		printf 'ExecStart=%s compose --project-name %s --env-file "%s" -f "%s" up -d\n' \
			"$docker_path" "$COMPOSE_PROJECT" "$ENV_FILE" "$COMPOSE_FILE"
		printf 'ExecStop=%s compose --project-name %s --env-file "%s" -f "%s" --profile tunnel --profile automations down --remove-orphans\n' \
			"$docker_path" "$COMPOSE_PROJECT" "$ENV_FILE" "$COMPOSE_FILE"
		printf 'TimeoutStartSec=600\n'
		printf 'TimeoutStopSec=120\n\n'
		printf '[Install]\n'
		printf 'WantedBy=default.target\n'
		printf '# User: %s\n' "$user"
	} | write_file_atomic "$UNIT_FILE" 0644
}

cmd_autostart() {
	local action=${1:-} user
	[[ -n $action ]] || die "autostart needs 'enable' or 'disable'."
	(($# > 0)) && shift
	case $action in
	enable)
		require_platform
		require_installed
		require_docker
		systemd_user_ready ||
			die "systemd user services are not available on this machine ('systemctl --user' failed). Autostart needs systemd; start the stack with 'software-factory start'."
		write_autostart_unit
		systemctl --user daemon-reload || die "systemd could not reload user units."
		systemctl --user enable --now software-factory.service ||
			die "systemd could not enable software-factory.service. Check 'systemctl --user status software-factory.service'."
		user=$(id -un 2>/dev/null || printf '%s' "${USER:-unknown}")
		if command -v loginctl >/dev/null 2>&1; then
			loginctl enable-linger "$user" >/dev/null 2>&1 ||
				warn "Could not enable lingering for ${user}; the factory starts after your next login. Run: sudo loginctl enable-linger ${user}"
		else
			warn "loginctl is not installed; the factory starts after your next login."
		fi
		info "Autostart enabled: ${UNIT_FILE}"
		;;
	disable)
		require_platform
		if systemd_user_ready; then
			systemctl --user disable --now software-factory.service >/dev/null 2>&1 ||
				warn "systemd could not disable software-factory.service; removing the unit file."
			rm -f -- "$UNIT_FILE"
			systemctl --user daemon-reload >/dev/null 2>&1 || true
		else
			rm -f -- "$UNIT_FILE"
			warn "systemd user services are not available; removed the unit file only."
		fi
		info "Autostart disabled."
		;;
	*) die "Unknown autostart action '${action}'. Use enable or disable." ;;
	esac
	return 0
}

cmd_automations() {
	local action=${1:-}
	[[ -n $action ]] || die "automations needs 'enable' or 'disable'."
	(($# > 0)) && shift
	require_platform
	require_installed
	case $action in
	enable)
		require_docker
		compose --profile automations up -d automation-worker
		printf 'enabled\n' | write_file_atomic "$AUTOMATIONS_MARKER" 0644
		info "Automation worker enabled. It restarts with 'software-factory start' while this marker exists."
		;;
	disable)
		require_docker
		compose --profile automations rm -sf automation-worker >/dev/null 2>&1 ||
			warn "Could not remove the automation worker container."
		rm -f -- "$AUTOMATIONS_MARKER"
		info "Automation worker disabled."
		;;
	*) die "Unknown automations action '${action}'. Use enable or disable." ;;
	esac
	return 0
}

doctor_ok() { printf '  ok    %s\n' "$*"; }
doctor_warn() { printf '  warn  %s\n' "$*"; }
doctor_fail() {
	printf '  FAIL  %s\n' "$*"
	DOCTOR_FAILURES=$((DOCTOR_FAILURES + 1))
}

cmd_doctor() {
	DOCTOR_FAILURES=0
	local os arch mode
	info "Software Factory doctor"
	os=$(uname -s 2>/dev/null || printf 'unknown')
	arch=$(uname -m 2>/dev/null || printf 'unknown')
	if [[ $os == Linux && ($arch == x86_64 || $arch == amd64) ]]; then
		doctor_ok "platform: Linux ${arch}"
	else
		doctor_fail "platform: Linux x86_64 required (found ${os} ${arch})"
	fi
	doctor_ok "installer: ${INSTALLER_VERSION}"
	doctor_ok "app dir: ${APP_DIR}"
	doctor_ok "data dir: ${DATA_DIR}"
	if [[ -d $APP_DIR ]]; then
		mode=$(stat -c '%a' -- "$APP_DIR" 2>/dev/null || printf '?')
		if [[ $mode == 700 ]]; then doctor_ok "app dir mode: 0700"; else doctor_warn "app dir mode is ${mode}, expected 0700"; fi
	else
		doctor_warn "app dir does not exist (not installed?)"
	fi
	if [[ -d $DATA_DIR ]]; then
		mode=$(stat -c '%a' -- "$DATA_DIR" 2>/dev/null || printf '?')
		if [[ $mode == 700 ]]; then doctor_ok "data dir mode: 0700"; else doctor_warn "data dir mode is ${mode}, expected 0700"; fi
	else
		doctor_warn "data dir does not exist"
	fi
	if [[ -f $LOGIN_FILE ]]; then
		mode=$(stat -c '%a' -- "$LOGIN_FILE" 2>/dev/null || printf '?')
		if [[ $mode == 600 ]]; then doctor_ok "login file: ${LOGIN_FILE} (0600)"; else doctor_warn "login file mode is ${mode}, expected 0600"; fi
	else
		doctor_warn "login file does not exist"
	fi
	if [[ -f $ENV_FILE ]]; then
		mode=$(stat -c '%a' -- "$ENV_FILE" 2>/dev/null || printf '?')
		if [[ $mode == 600 ]]; then doctor_ok "env file: ${ENV_FILE} (0600)"; else doctor_warn "env file mode is ${mode}, expected 0600"; fi
	else
		doctor_fail "env file missing: ${ENV_FILE} (run install)"
	fi
	if ! command -v docker >/dev/null 2>&1; then
		doctor_fail "docker: not on PATH"
	elif ! docker compose version >/dev/null 2>&1; then
		doctor_fail "docker compose: v2 plugin missing"
	elif ! docker info >/dev/null 2>&1; then
		doctor_fail "docker daemon: unreachable"
	else
		doctor_ok "docker: engine, Compose v2, daemon reachable"
		if [[ -f $ENV_FILE && -f $COMPOSE_FILE ]]; then
			if compose config --quiet >/dev/null 2>&1; then
				doctor_ok "compose: configuration valid"
			else
				doctor_fail "compose: configuration invalid (run compose-config)"
			fi
		fi
	fi
	if command -v curl >/dev/null 2>&1 && curl -fsS --max-time 5 -- "$(dashboard_url)/api/health" >/dev/null 2>&1; then
		doctor_ok "dashboard health: $(dashboard_url)/api/health"
	else
		doctor_warn "dashboard health: not reachable at $(dashboard_url)/api/health"
	fi
	if [[ -f $UNIT_FILE ]]; then doctor_ok "autostart: enabled"; else doctor_warn "autostart: disabled"; fi
	if automations_enabled; then doctor_ok "automations: enabled"; else doctor_warn "automations: disabled"; fi
	if ((DOCTOR_FAILURES > 0)); then
		info "doctor found ${DOCTOR_FAILURES} problem(s)."
		return 1
	fi
	info "doctor found no problems."
	return 0
}

refuse_purge_path() {
	local dir=$1
	[[ -n $dir && $dir == /* ]] || die "Refusing to purge relative path '${dir}'."
	case $dir in
	/ | /root | /home | /usr | /etc | /var | /opt | /srv | /tmp | /mnt | /media)
		die "Refusing to purge the system path ${dir}."
		;;
	esac
	if [[ $dir == "$HOME" ]]; then
		die "Refusing to purge your home directory."
	fi
	case "${HOME}/" in
	"$dir"/*) die "Refusing to purge ${dir}: it contains your home directory." ;;
	esac
}

cmd_uninstall() {
	local purge=0 yes=0 link
	while (($# > 0)); do
		case $1 in
		--purge) purge=1 ;;
		--yes) yes=1 ;;
		-h | --help)
			cmd_help
			return 0
			;;
		*) die "Unknown uninstall option '$1'. Run 'software-factory help'." ;;
		esac
		shift
	done
	require_platform
	if ((purge)) && ((!yes)); then
		die "Refusing to purge without --yes. Run 'software-factory uninstall --purge --yes' to delete the app and data directories."
	fi

	if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1 && [[ -f $ENV_FILE && -f $COMPOSE_FILE ]]; then
		stop_stack >/dev/null 2>&1 || warn "Could not stop the containers; continuing with uninstall."
	fi
	if [[ -f $UNIT_FILE ]]; then
		if systemd_user_ready; then
			systemctl --user disable --now software-factory.service >/dev/null 2>&1 || true
			systemctl --user daemon-reload >/dev/null 2>&1 || true
		fi
		rm -f -- "$UNIT_FILE"
	fi
	link="$BIN_DIR/software-factory"
	if [[ -L $link ]]; then
		if [[ $(readlink -f -- "$link" 2>/dev/null || true) == "$APP_DIR/install.sh" ]]; then
			rm -f -- "$link"
		else
			warn "Left ${link} in place because it points somewhere else."
		fi
	fi

	if ((purge)); then
		refuse_purge_path "$APP_DIR"
		refuse_purge_path "$DATA_DIR"
		if [[ $APP_DIR == "$DATA_DIR" ]]; then
			rm -rf -- "$APP_DIR"
		else
			rm -rf -- "$APP_DIR" "$DATA_DIR"
		fi
		if [[ -d $BIN_DIR ]]; then
			rmdir -- "$BIN_DIR" 2>/dev/null || true
		fi
		info "Uninstalled Software Factory. Deleted ${APP_DIR} and ${DATA_DIR}."
	else
		info "Uninstalled Software Factory. Data is kept in ${DATA_DIR}."
		info "Add --purge --yes to delete ${APP_DIR} and ${DATA_DIR}."
	fi
	return 0
}

cmd_compose_config() {
	DAEMON_CHECK=0
	require_platform
	validate_paths
	resolve_config
	validate_ports
	validate_version
	prepare_files
	require_docker
	printf '# compose file: %s\n' "$COMPOSE_FILE"
	cat -- "$COMPOSE_FILE"
	compose config --quiet
	printf '# docker compose config --quiet: valid\n'
	return 0
}

cmd_version() {
	local tag
	tag=$VERSION
	if [[ -z ${FACTORY_VERSION:-} && -f $ENV_FILE ]]; then
		tag=$(env_get "$ENV_FILE" FACTORY_VERSION || true)
	fi
	printf 'software-factory installer %s\n' "$INSTALLER_VERSION"
	printf 'image tag: %s\n' "${tag:-latest}"
	printf 'compose project: %s\n' "$COMPOSE_PROJECT"
}

cmd_help() {
	cat <<'HELP'
Usage: software-factory <command> [options]

Install and run the Software Factory Local Factory with Docker on Linux x86_64.
Without a command, install runs.

Commands:
  install            Install and start the Local Factory (creates .env and login)
  start              Start the stack and wait for the dashboard health check
  stop               Stop the stack and keep data
  restart            Restart the stack and wait for the dashboard health check
  status             Show paths, URLs, login, tunnel, autostart and automations
  open [--no-open]   Open the dashboard setup page, or print its URL
  logs [service]     Follow container logs (all services by default)
  upgrade [--version <tag>]   Move to latest, or to one published tag
                     Pull and run another image tag, restore the old tag if health fails
  tunnel set --token <token> --public-url <https URL>
                     Configure Cloudflare Tunnel and recreate backend/web
  tunnel clear       Remove the tunnel configuration
  tunnel status      Report whether the tunnel is configured
  autostart enable|disable
                     Install or remove the systemd user unit (no root needed)
  automations enable|disable
                     Start or remove the automation worker Compose profile
  doctor             Diagnose platform, Docker, permissions and health
  compose-config     Write the Compose file and run 'docker compose config'
  uninstall [--purge --yes]
                     Stop the stack; --purge also deletes app and data directories
  version            Print the installer and image versions
  help               Show this help

Install options:
  --no-open          Do not open the browser
  --skip-pull        Do not run 'docker compose pull' (use locally built images)
  --start-at-login   Enable the systemd user unit after a successful install
  --dry-run          Write the environment and Compose files, run no Docker commands
  --help             Show this help

Environment:
  FACTORY_APP_DIR         App directory (default: $XDG_DATA_HOME/software-factory)
  FACTORY_DATA_DIR        Data directory (default: ~/.software-factory)
  FACTORY_VERSION         Image tag (default: latest)
  FACTORY_BACKEND_PORT    Backend port (default: 8000)
  FACTORY_DASHBOARD_PORT  Dashboard port (default: 3000)
  FACTORY_BACKEND_IMAGE / DASHBOARD_WEB_IMAGE / FACTORY_AUTOMATION_WORKER_IMAGE
                          Image overrides
  FACTORY_SKIP_PULL=1     Skip 'docker compose pull' during install (local images)
  FACTORY_NO_OPEN=1       Do not open the browser
  XDG_BIN_HOME            Where the 'software-factory' command is linked (default: ~/.local/bin)

The installer is Linux x86_64 only. macOS and Windows are not supported.
HELP
}

main() {
	local command="install"
	if (($# > 0)); then
		case $1 in
		-h | --help)
			command="help"
			shift
			;;
		--version)
			command="version"
			shift
			;;
		-*) ;;
		*)
			command=$1
			shift
			;;
		esac
	fi
	case $command in
	install) cmd_install "$@" ;;
	start) cmd_start ;;
	stop) cmd_stop ;;
	restart) cmd_restart ;;
	status) cmd_status ;;
	open) cmd_open "$@" ;;
	logs) cmd_logs "$@" ;;
	upgrade) cmd_upgrade "$@" ;;
	tunnel) cmd_tunnel "$@" ;;
	autostart) cmd_autostart "$@" ;;
	automations) cmd_automations "$@" ;;
	doctor) cmd_doctor ;;
	compose-config) cmd_compose_config ;;
	uninstall) cmd_uninstall "$@" ;;
	version | --version) cmd_version ;;
	help | --help | -h) cmd_help ;;
	*) die "Unknown command '${command}'. Run 'software-factory help'." ;;
	esac
}

main "$@"
