#!/bin/sh
# Software Factory trusted-device installer and local agent.
#
# Install (run by the Factory Backend through T3 terminal, never typed by hand):
#   installer.sh install --backend <origin> --device <id> --token <one-time-token>
#
# Installed as ~/.local/bin/software-factory-device, which supports:
#   software-factory-device status
#   software-factory-device refresh
#   software-factory-device context [--json]
#   software-factory-device remove
#
# The bundle is encrypted to a key generated here. The private key never leaves this computer.

set -u
umask 077
LC_ALL=C
export LC_ALL

CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/software-factory"
SSH_DIR="$HOME/.ssh"
AGENT_DIR="$HOME/.local/bin"
AGENT="$AGENT_DIR/software-factory-device"
SSH_KEY="$SSH_DIR/software-factory_id_ed25519"
SSH_KNOWN_HOSTS="$SSH_DIR/software-factory_known_hosts"
SSH_CONFIG="$SSH_DIR/config"
DEVICE_ENV="$CONFIG_DIR/device.env"
ENCRYPTION_KEY="$CONFIG_DIR/enc.key"
ENCRYPTION_CERT="$CONFIG_DIR/enc.crt"
WORKSTATION_JSON="$CONFIG_DIR/workstation.json"
WORKSTATION_MARKDOWN="$CONFIG_DIR/workstation.md"
DEVICE_NAME_FILE="$CONFIG_DIR/device_name"
GITHUB_ORG_FILE="$CONFIG_DIR/github_org"
GIT_HELPER="$CONFIG_DIR/git-credential-device"

BLOCK_BEGIN="# BEGIN software-factory trusted device"
BLOCK_END="# END software-factory trusted device"
WS_BEGIN="# BEGIN software-factory workstation context"
WS_END="# END software-factory workstation context"
SSH_BEGIN="# BEGIN software-factory trusted device"
SSH_END="# END software-factory trusted device"
HOST_ALIAS="${SOFTWARE_FACTORY_HOST_ALIAS:-factory-host}"

TMP_DIR=""
cleanup() { [ -n "$TMP_DIR" ] && rm -rf "$TMP_DIR"; }
trap cleanup EXIT HUP INT TERM

fail() {
	printf '\n__SF_DEVICE_ERROR__ %s\n' "$1"
	exit 1
}

ok() {
	printf '\n__SF_DEVICE_OK__ %s\n' "$1"
}

status_line() {
	printf '__SF_DEVICE_STATUS__%s=%s\n' "$1" "$2"
}

openshell_state() {
	arch="$(uname -m 2>/dev/null || printf 'unknown')"
	docker_state="missing"
	if command -v docker >/dev/null 2>&1; then
		if docker info >/dev/null 2>&1; then
			docker_state="ready"
		else
			docker_state="not-running"
		fi
	fi
	openshell_cli="missing"
	if command -v openshell >/dev/null 2>&1; then
		openshell_cli="ready"
	fi
	landlock="no"
	if [ -r /sys/kernel/security/lsm ] && grep -qw landlock /sys/kernel/security/lsm 2>/dev/null; then
		landlock="yes"
	fi
	tailscale_ssh="missing"
	if command -v tailscale >/dev/null 2>&1; then
		if tailscale status --json 2>/dev/null | grep -q 'https://tailscale.com/cap/ssh'; then
			tailscale_ssh="ready"
		else
			tailscale_ssh="disabled"
		fi
	fi
	ready="no"
	if [ "$arch" = "x86_64" ] && [ "$docker_state" = "ready" ] && [ "$openshell_cli" = "ready" ] && [ "$landlock" = "yes" ] && [ "$tailscale_ssh" = "ready" ]; then
		ready="yes"
	fi
	printf 'arch=%s docker=%s openshell=%s landlock=%s tailscale_ssh=%s ready=%s\n' "$arch" "$docker_state" "$openshell_cli" "$landlock" "$tailscale_ssh" "$ready"
}

write_workstation_context() {
	device_id="$1"
	hostname="$(hostname_value)"
	state="$(openshell_state)"
	arch="$(printf '%s\n' "$state" | sed -n 's/.*arch=\([^ ]*\).*/\1/p')"
	docker_state="$(printf '%s\n' "$state" | sed -n 's/.*docker=\([^ ]*\).*/\1/p')"
	openshell_cli="$(printf '%s\n' "$state" | sed -n 's/.*openshell=\([^ ]*\).*/\1/p')"
	landlock="$(printf '%s\n' "$state" | sed -n 's/.*landlock=\([^ ]*\).*/\1/p')"
	tailscale_ssh="$(printf '%s\n' "$state" | sed -n 's/.*tailscale_ssh=\([^ ]*\).*/\1/p')"
	ready="$(printf '%s\n' "$state" | sed -n 's/.*ready=\([^ ]*\).*/\1/p')"
	capabilities="docker"
	if [ "$openshell_cli" = "ready" ] && [ "$docker_state" = "ready" ]; then
		capabilities="docker,openshell"
	fi
	[ -n "$ready" ] || ready="no"
	case "$capabilities" in
	*docker,openshell*) capabilities_json='["docker","openshell"]' ;;
	*) capabilities_json='["docker"]' ;;
	esac
	mkdir -p "$CONFIG_DIR"
	cat >"$WORKSTATION_JSON" <<EOF
{
  "kind": "trusted-device",
  "label": "Trusted Device",
  "backend": "native",
  "isolation": "none",
  "device_id": "$device_id",
  "hostname": "$hostname",
  "platform": {"os": "Linux", "arch": "$arch"},
  "openshell": {"ready": "$ready", "docker": "$docker_state", "cli": "$openshell_cli", "landlock": "$landlock", "tailscale_ssh": "$tailscale_ssh"},
  "resources": {"cpu": {"request": "unknown", "limit": "unknown"}, "memory": {"request_mib": "unknown", "limit_mib": "unknown"}, "burst": "unknown"},
  "capabilities": $capabilities_json
}
EOF
	cat >"$WORKSTATION_MARKDOWN" <<EOF
## Workstation Context

You are on a **Trusted Device**.

- Kind: \`trusted-device\`
- Backend: \`native\`
- Isolation: \`none\`
- Device id: \`$device_id\`
- Hostname: \`$hostname\`
- Platform: Linux $arch
- OpenShell: $ready (Docker $docker_state, CLI $openshell_cli, Tailscale SSH $tailscale_ssh)
- CPU: request unknown, limit unknown
- Memory: request unknown, limit unknown
- Burst: unknown

This identity describes where you run, not what you may access: a sandbox's access is separate from this device's access. Factory Host and GitHub access belong to this Trusted Device.
EOF
	chmod 600 "$WORKSTATION_JSON" "$WORKSTATION_MARKDOWN"
	for target in "$HOME/.config/opencode/AGENTS.md" "$HOME/.codex/AGENTS.md" "$HOME/.claude/CLAUDE.md"; do
		mkdir -p "$(dirname "$target")"
		touch "$target"
		remove_block "$target" "$WS_BEGIN" "$WS_END" 2>/dev/null || true
		{
			printf '%s\n' "$WS_BEGIN"
			cat "$WORKSTATION_MARKDOWN"
			printf '%s\n' "$WS_END"
		} >>"$target"
	done
}

b64d() {
	if printf '' | base64 -d >/dev/null 2>&1; then base64 -d; else base64 -D; fi
}

hostname_value() {
	hostname 2>/dev/null || uname -n 2>/dev/null || printf 'unknown\n'
}

require_tools() {
	missing=""
	for tool in curl openssl ssh-keygen ssh; do
		command -v "$tool" >/dev/null 2>&1 || missing="$missing $tool"
	done
	[ -z "$missing" ] || fail "This computer is missing required tools:$missing. Install them and add the device again."
}

remove_block() {
	file="$1"
	begin="$2"
	end="$3"
	[ -f "$file" ] || return 0
	tmp="$file.software-factory.$$"
	awk -v begin="$begin" -v end="$end" '
        $0 == begin { skip = 1; next }
        $0 == end { skip = 0; next }
        !skip { print }
    ' "$file" >"$tmp" || {
		rm -f "$tmp"
		return 1
	}
	mv "$tmp" "$file"
}

append_env_block() {
	file="$1"
	remove_block "$file" "$BLOCK_BEGIN" "$BLOCK_END" || return 1
	{
		printf '%s\n' "$BLOCK_BEGIN"
		printf 'if [ -x "%s" ]; then GH_TOKEN="$("%s" github-token 2>/dev/null || true)"; [ -n "$GH_TOKEN" ] && export GH_TOKEN; fi\n' "$AGENT" "$AGENT"
		printf 'if [ -r "%s" ]; then GH_ORG_NAME="$(cat "%s")"; export GH_ORG_NAME; fi\n' "$GITHUB_ORG_FILE" "$GITHUB_ORG_FILE"
		printf 'export WORKSTATION_KIND=trusted-device\n'
		printf 'export WORKSTATION_LABEL="Trusted Device"\n'
		printf 'export WORKSTATION_BACKEND=native\n'
		printf 'export WORKSTATION_ISOLATION=none\n'
		printf 'export WORKSTATION_CONTEXT_FILE="%s"\n' "$WORKSTATION_JSON"
		printf 'export WORKSTATION_CONTEXT_MARKDOWN="%s"\n' "$WORKSTATION_MARKDOWN"
		printf 'export WORKSTATION_ACCESS_GITHUB=device\n'
		printf 'export WORKSTATION_ACCESS_FACTORY_HOST=device\n'
		printf 'export WORKSTATION_CPU_REQUEST=unknown\n'
		printf 'export WORKSTATION_CPU_LIMIT=unknown\n'
		printf 'export WORKSTATION_MEMORY_REQUEST_MIB=unknown\n'
		printf 'export WORKSTATION_MEMORY_LIMIT_MIB=unknown\n'
		printf 'export WORKSTATION_BURST=unknown\n'
		printf 'if [ -r "%s" ]; then . "%s"; export WORKSTATION_DEVICE_ID="$DEVICE_ID"; fi\n' "$DEVICE_ENV" "$DEVICE_ENV"
		printf '%s\n' "$BLOCK_END"
	} >>"$file"
}

apply_shell_environment() {
	mkdir -p "$HOME"
	[ -f "$HOME/.profile" ] || : >"$HOME/.profile"
	for file in "$HOME/.profile" "$HOME/.bash_profile" "$HOME/.bashrc" "$HOME/.zshrc" "$HOME/.zprofile"; do
		[ -f "$file" ] || continue
		append_env_block "$file" || fail "Could not update $file."
	done
}

apply_ssh_config() {
	host="$1"
	user="$2"
	port="$3"
	mkdir -p "$SSH_DIR"
	chmod 700 "$SSH_DIR" 2>/dev/null || true
	[ -f "$SSH_CONFIG" ] || : >"$SSH_CONFIG"
	chmod 600 "$SSH_CONFIG" 2>/dev/null || true
	remove_block "$SSH_CONFIG" "$SSH_BEGIN" "$SSH_END" || fail "Could not update the SSH config."
	{
		printf '%s\n' "$SSH_BEGIN"
		printf 'Host %s\n' "$HOST_ALIAS"
		printf '  HostName %s\n' "$host"
		printf '  User %s\n' "$user"
		printf '  Port %s\n' "$port"
		printf '  IdentityFile %s\n' "$SSH_KEY"
		printf '  IdentitiesOnly yes\n'
		printf '  UserKnownHostsFile %s\n' "$SSH_KNOWN_HOSTS"
		printf '  GlobalKnownHostsFile /dev/null\n'
		printf '  StrictHostKeyChecking yes\n'
		printf '%s\n' "$SSH_END"
	} >>"$SSH_CONFIG"
}

apply_github_config() {
	org="${1:-}"
	if [ -n "$org" ]; then
		printf '%s\n' "$org" >"$GITHUB_ORG_FILE"
		chmod 600 "$GITHUB_ORG_FILE"
	else
		rm -f "$GITHUB_ORG_FILE"
	fi
	mkdir -p "$CONFIG_DIR"
	cat >"$GIT_HELPER" <<'EOF'
#!/bin/sh
[ "${1:-}" = get ] || exit 0
token="$("$HOME/.local/bin/software-factory-device" github-token 2>/dev/null)" || exit 1
[ -n "$token" ] || exit 1
printf 'username=x-access-token\npassword=%s\n' "$token"
EOF
	chmod 700 "$GIT_HELPER"
	rm -f "$CONFIG_DIR/github_token" "$CONFIG_DIR/git-credentials"
	if command -v git >/dev/null 2>&1; then
		git config --global --replace-all credential.https://github.com.helper \
			"$GIT_HELPER" >/dev/null 2>&1 || true
	fi
}

apply_bundle() {
	bundle="$1"
	value() {
		grep -E "^$1=" "$bundle" 2>/dev/null | head -n 1 | cut -d= -f2-
	}
	host="$(value factory_host_host)"
	user="$(value factory_host_user)"
	port="$(value factory_host_port)"
	known="$(value factory_host_known_hosts_b64)"
	org="$(value github_org)"
	client="$(value client_token_b64)"
	device="$(value device_id)"
	backend="$(value backend)"
	[ -n "$host" ] && [ -n "$user" ] && [ -n "$port" ] || fail "The Factory bundle is missing its Factory Host connection."
	[ -n "$known" ] || fail "The Factory bundle is missing the Factory Host host key."
	[ -n "$client" ] || fail "The Factory bundle is missing its device credential."

	mkdir -p "$CONFIG_DIR" "$SSH_DIR" "$AGENT_DIR"
	chmod 700 "$CONFIG_DIR" "$SSH_DIR" "$AGENT_DIR" 2>/dev/null || true

	printf '%s' "$known" | b64d >"$SSH_KNOWN_HOSTS" || fail "The Factory Host host key could not be read."
	chmod 600 "$SSH_KNOWN_HOSTS"
	printf '%s' "$client" | b64d >/tmp/sf-client-token.$$ || fail "The device credential could not be read."
	client_token_value="$(cat /tmp/sf-client-token.$$)"
	rm -f /tmp/sf-client-token.$$

	{
		printf 'DEVICE_ID=%s\n' "$device"
		printf 'BACKEND=%s\n' "$backend"
		printf 'CLIENT_TOKEN=%s\n' "$client_token_value"
	} >"$DEVICE_ENV"
	chmod 600 "$DEVICE_ENV"
	apply_github_config "$org"
	apply_ssh_config "$host" "$user" "$port"
	apply_shell_environment
	write_workstation_context "$device"
	status_line factory_host configured
	status_line github configured
}

load_identity() {
	if [ -f "$CONFIG_DIR/enc.key" ] && [ -f "$CONFIG_DIR/device.env" ]; then
		. "$CONFIG_DIR/device.env"
	else
		printf 'installed=no\n'
		return 1
	fi
	[ -n "${DEVICE_ID:-}" ] && [ -n "${BACKEND:-}" ] && [ -n "${CLIENT_TOKEN:-}" ] || return 1
	printf 'installed=yes\n'
	status_line device_id "$DEVICE_ID"
	return 0
}

fetch_github_token() {
	[ -f "$DEVICE_ENV" ] || return 1
	. "$DEVICE_ENV"
	[ -n "${DEVICE_ID:-}" ] && [ -n "${BACKEND:-}" ] && [ -n "${CLIENT_TOKEN:-}" ] || return 1
	tmp="$(mktemp)" || return 1
	code="$(curl -sS --max-time 20 -o "$tmp" -w '%{http_code}' \
		-H "Authorization: Bearer $CLIENT_TOKEN" \
		--data-urlencode "device_id=$DEVICE_ID" \
		"${BACKEND%/}/api/device-access/device-token" 2>/dev/null)" || {
		rm -f "$tmp"
		return 1
	}
	if [ "$code" != "200" ]; then
		rm -f "$tmp"
		return 1
	fi
	token="$(sed -n 's/.*"token"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$tmp" | head -n 1)"
	rm -f "$tmp"
	[ -n "$token" ] || return 1
	printf '%s' "$token"
}

run_status() {
	if ! load_identity >/dev/null 2>&1; then
		printf 'installed=no\n'
		printf '__SF_DEVICE_ERROR__Factory access is not installed on this computer.\n'
		return 1
	fi
	. "$CONFIG_DIR/device.env"
	printf 'installed=yes\n'
	status_line device_id "$DEVICE_ID"
	if [ -f "$SSH_KEY" ] && [ -f "$SSH_KNOWN_HOSTS" ]; then status_line ssh_key present; else status_line ssh_key missing; fi
	if token="$(fetch_github_token)" && [ -n "$token" ]; then
		status_line github_token available
		if curl -fsS --max-time 15 -o /dev/null -H "Authorization: Bearer $token" https://api.github.com/user 2>/dev/null; then
			status_line github ok
		else
			status_line github failed
		fi
		unset token
	else
		status_line github_token missing
		status_line github failed
	fi
	if command -v ssh >/dev/null 2>&1 && ssh -o BatchMode=yes -o ConnectTimeout=8 "$HOST_ALIAS" true >/dev/null 2>&1; then
		status_line factory_host ok
	else
		status_line factory_host failed
	fi
	if command -v git >/dev/null 2>&1 && [ -f "$GIT_HELPER" ]; then
		status_line git configured
	else
		status_line git missing
	fi
	state="$(openshell_state)"
	arch="$(printf '%s\n' "$state" | sed -n 's/.*arch=\([^ ]*\).*/\1/p')"
	docker_state="$(printf '%s\n' "$state" | sed -n 's/.*docker=\([^ ]*\).*/\1/p')"
	openshell_cli="$(printf '%s\n' "$state" | sed -n 's/.*openshell=\([^ ]*\).*/\1/p')"
	landlock="$(printf '%s\n' "$state" | sed -n 's/.*landlock=\([^ ]*\).*/\1/p')"
	tailscale_ssh="$(printf '%s\n' "$state" | sed -n 's/.*tailscale_ssh=\([^ ]*\).*/\1/p')"
	ready="$(printf '%s\n' "$state" | sed -n 's/.*ready=\([^ ]*\).*/\1/p')"
	status_line arch "$arch"
	status_line docker "$docker_state"
	status_line openshell "$openshell_cli"
	status_line landlock "$landlock"
	status_line tailscale_ssh "$tailscale_ssh"
	status_line openshell_ready "$ready"
	write_workstation_context "$DEVICE_ID"
	printf '__SF_DEVICE_OK__ status\n'
}

context_mode() {
	load_identity >/dev/null 2>&1 || fail "Factory access is not installed on this computer."
	. "$CONFIG_DIR/device.env"
	write_workstation_context "$DEVICE_ID"
	if [ "${1:-}" = "--json" ] && [ -f "$WORKSTATION_JSON" ]; then
		cat "$WORKSTATION_JSON"
	else
		cat "$WORKSTATION_MARKDOWN"
	fi
}

install_mode() {
	BACKEND=""
	DEVICE=""
	TOKEN=""
	while [ $# -gt 0 ]; do
		case "$1" in
		--backend)
			BACKEND="${2:-}"
			shift 2
			;;
		--device)
			DEVICE="${2:-}"
			shift 2
			;;
		--token)
			TOKEN="${2:-}"
			shift 2
			;;
		*) fail "Unknown install argument: $1" ;;
		esac
	done
	[ -n "$BACKEND" ] && [ -n "$DEVICE" ] && [ -n "$TOKEN" ] || fail "The Factory install command is incomplete."
	case "$BACKEND" in http://* | https://*) : ;; *) fail "The Factory Backend address is invalid." ;; esac
	require_tools
	TMP_DIR="$(mktemp -d)" || fail "A temporary directory could not be created."
	BACKEND="${BACKEND%/}"

	openssl req -x509 -newkey rsa:3072 -keyout "$TMP_DIR/enc.key" -out "$TMP_DIR/enc.crt" \
		-days 2 -nodes -subj "/CN=software-factory-device-$DEVICE" -sha256 >/dev/null 2>&1 ||
		fail "An encryption key could not be generated with OpenSSL."
	ssh-keygen -q -t ed25519 -N "" -C "software-factory-device:$DEVICE" -f "$TMP_DIR/id_ed25519" ||
		fail "An SSH key could not be generated."
	chmod 600 "$TMP_DIR/enc.key" "$TMP_DIR/id_ed25519"

	code="$(curl -sS --max-time 60 -o "$TMP_DIR/bundle" -w '%{http_code}' \
		-H "Authorization: Bearer $TOKEN" \
		--data-urlencode "device_id=$DEVICE" \
		--data-urlencode "certificate@$TMP_DIR/enc.crt" \
		--data-urlencode "ssh_public_key@$TMP_DIR/id_ed25519.pub" \
		--data-urlencode "hostname=$(hostname_value)" \
		"$BACKEND/api/device-access/install" 2>/dev/null)" || fail "The Factory Backend could not be reached."
	[ "$code" = "200" ] || {
		cat "$TMP_DIR/bundle" 2>/dev/null
		fail "The Factory refused device access (HTTP $code)."
	}

	openssl smime -decrypt -binary -inform PEM -in "$TMP_DIR/bundle" -inkey "$TMP_DIR/enc.key" \
		-out "$TMP_DIR/bundle.env" 2>/dev/null || fail "The Factory bundle could not be decrypted."
	mkdir -p "$CONFIG_DIR" "$SSH_DIR"
	cp "$TMP_DIR/enc.key" "$ENCRYPTION_KEY"
	chmod 600 "$ENCRYPTION_KEY"
	cp "$TMP_DIR/enc.crt" "$ENCRYPTION_CERT"
	chmod 600 "$ENCRYPTION_CERT"
	cp "$TMP_DIR/id_ed25519" "$SSH_KEY"
	chmod 600 "$SSH_KEY"
	cp "$TMP_DIR/id_ed25519.pub" "$SSH_KEY.pub"
	chmod 644 "$SSH_KEY.pub"
	mkdir -p "$AGENT_DIR"
	cp "$0" "$AGENT" || fail "The local device agent could not be installed."
	chmod 755 "$AGENT"
	apply_bundle "$TMP_DIR/bundle.env"
	printf '\n__SF_DEVICE_INSTALLED__ installed\n'
	run_status || true
	exit 0
}

refresh_mode() {
	load_identity >/dev/null 2>&1 || fail "Factory access is not installed on this computer."
	. "$CONFIG_DIR/device.env"
	require_tools
	TMP_DIR="$(mktemp -d)" || fail "A temporary directory could not be created."
	BACKEND="${BACKEND%/}"
	code="$(curl -sS --max-time 60 -o "$TMP_DIR/bundle" -w '%{http_code}' \
		-H "Authorization: Bearer $CLIENT_TOKEN" \
		--data-urlencode "device_id=$DEVICE_ID" \
		"$BACKEND/api/device-access/bundle" 2>/dev/null)" || fail "The Factory Backend could not be reached."
	[ "$code" = "200" ] || {
		cat "$TMP_DIR/bundle" 2>/dev/null
		fail "The Factory refused to refresh access (HTTP $code)."
	}
	openssl smime -decrypt -binary -inform PEM -in "$TMP_DIR/bundle" -inkey "$ENCRYPTION_KEY" \
		-out "$TMP_DIR/bundle.env" 2>/dev/null || fail "The refreshed bundle could not be decrypted."
	agent_tmp="$TMP_DIR/software-factory-device"
	agent_code="$(curl -sS --max-time 30 -o "$agent_tmp" -w '%{http_code}' \
		-H "Authorization: Bearer $CLIENT_TOKEN" \
		"$BACKEND/api/device-access/installer.sh?device=$DEVICE_ID" 2>/dev/null || printf '000')"
	if [ "$agent_code" = "200" ] && grep -q 'run_status()' "$agent_tmp" 2>/dev/null; then
		mkdir -p "$AGENT_DIR"
		cp "$agent_tmp" "$AGENT"
		chmod 755 "$AGENT"
	fi
	apply_bundle "$TMP_DIR/bundle.env"
	printf '\n__SF_DEVICE_REFRESHED__ refreshed\n'
	run_status || true
	exit 0
}

remove_mode() {
	TMP_DIR="$(mktemp -d)" || TMP_DIR=""
	remove_block "$SSH_CONFIG" "$SSH_BEGIN" "$SSH_END" 2>/dev/null || true
	for file in "$HOME/.profile" "$HOME/.bash_profile" "$HOME/.bashrc" "$HOME/.zshrc" "$HOME/.zprofile"; do
		remove_block "$file" "$BLOCK_BEGIN" "$BLOCK_END" 2>/dev/null || true
	done
	for file in "$HOME/.config/opencode/AGENTS.md" "$HOME/.codex/AGENTS.md" "$HOME/.claude/CLAUDE.md"; do
		remove_block "$file" "$WS_BEGIN" "$WS_END" 2>/dev/null || true
	done
	if command -v git >/dev/null 2>&1; then
		git config --global --unset-all credential.https://github.com.helper >/dev/null 2>&1 || true
	fi
	rm -f "$SSH_KEY" "$SSH_KEY.pub" "$SSH_KNOWN_HOSTS"
	rm -f "$GIT_HELPER" "$GITHUB_ORG_FILE" "$CONFIG_DIR/github_token" "$CONFIG_DIR/git-credentials" "$ENCRYPTION_KEY" "$ENCRYPTION_CERT" "$DEVICE_ENV"
	rm -f "$WORKSTATION_JSON" "$WORKSTATION_MARKDOWN" "$DEVICE_NAME_FILE"
	rm -rf "$CONFIG_DIR"
	rm -f "$AGENT"
	printf '__SF_DEVICE_REMOVED__ removed\n'
}

case "${1:-}" in
install)
	shift
	install_mode "$@"
	;;
refresh) refresh_mode ;;
status) run_status ;;
context)
	shift
	context_mode "$@"
	;;
github-token) fetch_github_token || exit 1 ;;
remove) remove_mode ;;
*)
	printf 'Usage: %s <install|status|refresh|context|github-token|remove>\n' "$0"
	exit 2
	;;
esac
