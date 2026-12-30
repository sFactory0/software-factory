#!/usr/bin/env bash
set -euo pipefail

BRANCH="${1:-main}"

# --- startup stages (begin) ---
# Each optional block of this launch lives in startup.d/<phase>/NN-name.sh next to this script. The Launch Option
# registry (sandbox/launch_options) declares the phases, and which option owns which stage and in what order; this
# script runs the phases in order and sources the stage scripts of a phase in file order. A stage script guards
# itself on the ENABLE_* variable its option sets. Without startup.d the script refuses to start.
STARTUP_STAGES_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/startup.d"
if [ ! -d "$STARTUP_STAGES_DIR" ]; then
    echo "ERROR: startup stage directory $STARTUP_STAGES_DIR is missing. startup.sh and startup.d are baked into the image together; refusing to start without the stage scripts." >&2
    exit 1
fi
run_startup_phase() {
    local __startup_phase="$1" __startup_stage __startup_found=0
    for __startup_stage in "$STARTUP_STAGES_DIR/$__startup_phase"/*.sh; do
        [ -f "$__startup_stage" ] || continue
        __startup_found=1
        # shellcheck source=/dev/null
        source "$__startup_stage"
    done
    if [ "$__startup_found" -eq 0 ]; then
        echo "ERROR: no stage scripts for startup phase '$__startup_phase' in $STARTUP_STAGES_DIR; refusing to skip it." >&2
        exit 1
    fi
}
# --- startup stages (end) ---

# Configure system timezone and environment clock
TARGET_TZ="${TZ:-${DEFAULT_TIMEZONE:-Asia/Kolkata}}"
export TZ="$TARGET_TZ"
grep -qxF "export TZ=\"$TARGET_TZ\"" ~/.bashrc 2>/dev/null || echo "export TZ=\"$TARGET_TZ\"" >> ~/.bashrc
grep -qxF "TZ=\"$TARGET_TZ\"" /etc/environment 2>/dev/null || echo "TZ=\"$TARGET_TZ\"" >> /etc/environment
if [ -f "/usr/share/zoneinfo/$TARGET_TZ" ]; then
    ln -sf "/usr/share/zoneinfo/$TARGET_TZ" /etc/localtime 2>/dev/null || true
    echo "$TARGET_TZ" > /etc/timezone 2>/dev/null || true
fi
# 0. Setup and start SSH server
mkdir -p /run/sshd /root/.ssh
ssh-keygen -A 2>/dev/null || true
if [ -n "${SSH_AUTHORIZED_KEY:-}" ]; then
    echo "$SSH_AUTHORIZED_KEY" > /root/.ssh/authorized_keys
fi
chmod 700 /root/.ssh
if [ -f /root/.ssh/authorized_keys ]; then
    chmod 600 /root/.ssh/authorized_keys
fi
/usr/sbin/sshd

run_startup_phase daemons

# 1. Decrypt repository fetch secret or organization token and clone repository
if [ "${RESUME_SNAPSHOT:-0}" = "1" ]; then
    echo "♻️  Resuming from filesystem snapshot..."

    # Discover target directory
    TARGET_DIR=""
    if [ -n "${GH_REPO:-}" ]; then
        REPO_NAME=$(basename "$GH_REPO")
        if [ -d "/root/$REPO_NAME" ]; then
            TARGET_DIR="/root/$REPO_NAME"
        fi
    fi
    TARGET_MARKER="/root/.workspace-target-dir"
    if [ ! -f "$TARGET_MARKER" ] && [ -f /etc/workspace-target-dir ]; then
        TARGET_MARKER="/etc/workspace-target-dir"
    fi
    if [ -z "$TARGET_DIR" ] && [ -f "$TARGET_MARKER" ]; then
        SAVED_DIR=$(cat "$TARGET_MARKER" 2>/dev/null || true)
        if [ -n "$SAVED_DIR" ] && [ -d "$SAVED_DIR" ]; then
            TARGET_DIR="$SAVED_DIR"
        fi
    fi
    if [ -z "$TARGET_DIR" ] && [ -f /etc/software-factory-version.json ]; then
        SAVED_DIR=$(python3 -c "import json; print(json.load(open('/etc/software-factory-version.json')).get('target_dir', ''))" 2>/dev/null || true)
        if [ -n "$SAVED_DIR" ] && [ -d "$SAVED_DIR" ]; then
            TARGET_DIR="$SAVED_DIR"
        fi
    fi
    if [ -z "$TARGET_DIR" ] && [ -n "${VIRTUAL_ENV:-}" ]; then
        VENV_PARENT=$(dirname "$VIRTUAL_ENV")
        if [ -d "$VENV_PARENT/.git" ]; then
            TARGET_DIR="$VENV_PARENT"
        fi
    fi
    if [ -z "$TARGET_DIR" ]; then
        for d in /root/*/; do
            dirname_base=$(basename "$d")
            case "$dirname_base" in
                *backup*|*.bak|*copy*) continue ;;
            esac
            if [ -d "${d}.git" ]; then
                TARGET_DIR="${d%/}"
                break
            fi
        done
    fi
    TARGET_DIR="${TARGET_DIR:-/root}"
    echo "$TARGET_DIR" > /root/.workspace-target-dir 2>/dev/null || true
    echo "$TARGET_DIR" > /etc/workspace-target-dir 2>/dev/null || true
    echo "📁 Workspace resolved to $TARGET_DIR"
    cd "$TARGET_DIR"
    if [ -d "$TARGET_DIR/.git" ] && git -C "$TARGET_DIR" remote get-url origin >/dev/null 2>&1; then
        git -C "$TARGET_DIR" config remote.origin.fetch "+refs/heads/*:refs/remotes/origin/*" 2>/dev/null || true
    fi
else
    if [ "${NO_REPO:-0}" = "1" ]; then
        echo "🏝️  No repository provided: skipping repository fetch."
        TARGET_DIR="/root/${APP_NAME:-sandbox}"
        mkdir -p "$TARGET_DIR"
        cd "$TARGET_DIR"
        if [ ! -d "$TARGET_DIR/.git" ]; then
            echo "🌱 Initializing empty Git repository with branch main in $TARGET_DIR..."
            git init -b main "$TARGET_DIR"
            cat << 'EOF' > "$TARGET_DIR/.gitignore"
.env
.env.*
node_modules/
dist/
.venv/
__pycache__/
*.pyc
EOF
            git -C "$TARGET_DIR" add .gitignore
            INIT_GIT_NAME="${TARGET_GIT_AUTHOR_NAME:-${DEFAULT_GIT_NAME:-${GIT_AUTHOR_NAME:-}}}"
            INIT_GIT_EMAIL="${TARGET_GIT_AUTHOR_EMAIL:-${DEFAULT_GIT_EMAIL:-${GIT_AUTHOR_EMAIL:-}}}"
            if [ -n "$INIT_GIT_NAME" ] && [ -n "$INIT_GIT_EMAIL" ]; then
                GIT_AUTHOR_NAME="$INIT_GIT_NAME" \
                GIT_AUTHOR_EMAIL="$INIT_GIT_EMAIL" \
                GIT_COMMITTER_NAME="$INIT_GIT_NAME" \
                GIT_COMMITTER_EMAIL="$INIT_GIT_EMAIL" \
                git -C "$TARGET_DIR" commit -m "initial commit" || true
            else
                echo "ℹ️ Git identity not configured: skipped initial commit."
            fi
        fi
        echo "📁 Workspace resolved to $TARGET_DIR"
    else
        if [ -z "${GH_REPO:-}" ]; then
            echo "ERROR: GH_REPO is not set." >&2
            exit 1
        fi

        DEFAULT_ORG="${GH_ORG_NAME:-}"
        if [[ "$GH_REPO" != *"/"* ]]; then
            if [ -z "$DEFAULT_ORG" ]; then
                echo "ERROR: GH_REPO ('$GH_REPO') has no owner prefix and GH_ORG_NAME is not set." >&2
                exit 1
            fi
            GH_REPO="${DEFAULT_ORG}/$GH_REPO"
        fi

        REPO_NAME=$(basename "$GH_REPO")
        TARGET_DIR="/root/$REPO_NAME"

        if [ ! -d "$TARGET_DIR" ]; then
            echo "🏝️  Cloning $GH_REPO (branch: $BRANCH)..."
            if [ "${FULL_CLONE:-0}" = "1" ]; then
                GIT_TERMINAL_PROMPT=0 git clone --quiet --branch "$BRANCH" --single-branch \
                    "https://github.com/${GH_REPO}.git" "$TARGET_DIR"
            else
                GIT_TERMINAL_PROMPT=0 git clone --quiet --depth 50 --branch "$BRANCH" --single-branch \
                    "https://github.com/${GH_REPO}.git" "$TARGET_DIR"
            fi
            git -C "$TARGET_DIR" config remote.origin.fetch "+refs/heads/*:refs/remotes/origin/*"
        fi

        cd "$TARGET_DIR"

        if ! git symbolic-ref -q HEAD >/dev/null; then
            echo "ERROR: '$BRANCH' resolved to a tag or detached commit. Only Git branches are supported." >&2
            exit 1
        fi
    fi
fi

if [ -n "$TARGET_DIR" ]; then
    echo "$TARGET_DIR" > /root/.workspace-target-dir 2>/dev/null || true
    echo "$TARGET_DIR" > /etc/workspace-target-dir 2>/dev/null || true
fi

# Scrub GH_REPO from environment so tooling and T3 Code dynamically detect git remotes
unset GH_REPO 2>/dev/null || true

# Materialize environment secrets from Central Config Store if provided
if [ -n "${VAULT_ENV_BUNDLE_B64:-}" ]; then
    echo "🔐 Materializing environment secrets bundle from config store into $TARGET_DIR..."
    python3 -c "
import base64, json, os, sys

bundle_b64 = os.environ.get('VAULT_ENV_BUNDLE_B64', '')
target_dir = sys.argv[1]
if bundle_b64:
    try:
        data = json.loads(base64.b64decode(bundle_b64).decode('utf-8'))
        def is_staging(name):
            return os.path.basename(str(name).replace(chr(92), '/')).strip().lower() == 'staging.env'
        # Staging Credentials are never delivered to a sandbox (ADR 0136), even if a bundle lists them.
        files = {k: v for k, v in data.get('files', {}).items() if not is_staging(k)}
        env_map_content = ''.join(l for l in data.get('env_map_content', '').splitlines(True) if '=' not in l or not is_staging(l.split('=', 1)[0]))
        mappings = [m for m in data.get('mappings', []) if not is_staging(m[0])]

        git_dir = os.path.join(target_dir, '.git')
        if os.path.isdir(git_dir):
            vault_dir = os.path.join(git_dir, 'env-vault')
            os.makedirs(vault_dir, exist_ok=True)
            os.chmod(vault_dir, 0o700)
            if env_map_content:
                map_file = os.path.join(vault_dir, 'env.map')
                with open(map_file, 'w', encoding='utf-8') as f:
                    f.write(env_map_content)
                os.chmod(map_file, 0o600)
            for src_name, content in files.items():
                vf = os.path.join(vault_dir, src_name)
                with open(vf, 'w', encoding='utf-8') as f:
                    f.write(content)
                os.chmod(vf, 0o600)

        for src, dest in mappings:
            if src in files:
                dest_path = os.path.join(target_dir, dest)
                os.makedirs(os.path.dirname(dest_path), exist_ok=True)
                with open(dest_path, 'w', encoding='utf-8') as f:
                    f.write(files[src])
                os.chmod(dest_path, 0o600)
    except Exception as e:
        print(f'Warning: Failed to unpack env bundle: {e}', file=sys.stderr)
" "$TARGET_DIR" 2>/dev/null || true
    # Prompts go into the agents' instruction files and scripts onto PATH (ADR 0241); the repository's own AGENTS.md is untouched.
    python3 "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/secrets_placement.py" 2>/dev/null || true
    unset VAULT_ENV_BUNDLE_B64 2>/dev/null || true
fi

if [ -n "${VAULT_DOTENV_B64:-}" ]; then
    if [ ! -f "$TARGET_DIR/.env" ]; then
        echo "🔐 Materializing environment secrets from config store into $TARGET_DIR/.env..."
        echo "$VAULT_DOTENV_B64" | base64 -d > "$TARGET_DIR/.env"
        chmod 600 "$TARGET_DIR/.env"
    fi
    if [ -d "$TARGET_DIR/.git" ]; then
        mkdir -p "$TARGET_DIR/.git/env-vault"
        chmod 700 "$TARGET_DIR/.git/env-vault" 2>/dev/null || true
        if [ ! -f "$TARGET_DIR/.git/env-vault/default.env" ]; then
            echo "$VAULT_DOTENV_B64" | base64 -d > "$TARGET_DIR/.git/env-vault/default.env"
            chmod 600 "$TARGET_DIR/.git/env-vault/default.env"
        fi
        if [ ! -f "$TARGET_DIR/.git/env-vault/env.map" ]; then
            printf "default.env=.env\n" > "$TARGET_DIR/.git/env-vault/env.map"
            chmod 600 "$TARGET_DIR/.git/env-vault/env.map"
        fi
    fi
    unset VAULT_DOTENV_B64 2>/dev/null || true
fi

# Auto-cache Resource Plane TLS Root CA certificate when domain is configured
RP_CA_FILE="/root/.config/resource-plane/ca.crt"
RP_DOMAIN_VAL="${RESOURCE_PLANE_DOMAIN:-${RESOURCE_PLANE_URL:-}}"
if [ -n "$RP_DOMAIN_VAL" ] && [ ! -s "$RP_CA_FILE" ]; then
    RP_BASE="${RP_DOMAIN_VAL%/}"
    case "$RP_BASE" in
        http://*|https://*) ;;
        *) RP_BASE="https://$RP_BASE" ;;
    esac
    mkdir -p /root/.config/resource-plane /root/.config/db-host 2>/dev/null || true
    TMP_CA_FILE="${RP_CA_FILE}.tmp.$$"
    if curl -fsSL --max-time 5 "${RP_BASE}/api/ca.crt" -o "$TMP_CA_FILE" 2>/dev/null && grep -q "BEGIN CERTIFICATE" "$TMP_CA_FILE" 2>/dev/null; then
        mv -f "$TMP_CA_FILE" "$RP_CA_FILE"
        chmod 644 "$RP_CA_FILE" 2>/dev/null || true
        ln -sf "$RP_CA_FILE" /root/.config/db-host/ca.crt 2>/dev/null || true
    else
        rm -f "$TMP_CA_FILE" 2>/dev/null || true
    fi
fi

# Configure repository-specific Git authorship from Central Config Store if provided
if [ -n "${TARGET_GIT_AUTHOR_NAME:-}" ]; then
    git -C "$TARGET_DIR" config --local user.name "$TARGET_GIT_AUTHOR_NAME"
fi
if [ -n "${TARGET_GIT_AUTHOR_EMAIL:-}" ]; then
    git -C "$TARGET_DIR" config --local user.email "$TARGET_GIT_AUTHOR_EMAIL"
fi
unset TARGET_GIT_AUTHOR_NAME TARGET_GIT_AUTHOR_EMAIL 2>/dev/null || true

if [ -f /root/.bash_aliases ]; then
    grep -qxF "source /root/.bash_aliases" ~/.bashrc 2>/dev/null || echo "source /root/.bash_aliases" >> ~/.bashrc
fi
grep -qxF "export HOSTNAME=0.0.0.0" ~/.bashrc 2>/dev/null || echo "export HOSTNAME=0.0.0.0" >> ~/.bashrc
grep -qxF "export PORT=${PORT:-3000}" ~/.bashrc 2>/dev/null || echo "export PORT=${PORT:-3000}" >> ~/.bashrc

# Ensure /usr/local/bin is present in PATH for all login and interactive shells
grep -qxF 'export PATH="/usr/local/bin:$PATH"' ~/.bashrc 2>/dev/null || echo 'export PATH="/usr/local/bin:$PATH"' >> ~/.bashrc

# Developer CLI Tooling Precedence:
# Workspace Repository ($TARGET_DIR/scripts) > Staged Dot Directory (/root/.scripts) > Pre-baked Image Binary (/usr/local/bin)

# 1. Staged scripts in /root/.scripts or /root/scripts overwrite base image fallbacks
for cmd in ghls ghpr ghclone push-repo-env pull-repo-env create-db create-s3 create-app; do
    cmd_py="${cmd//-/_}.py"
    if [ -f "/root/.scripts/$cmd" ] && [ ! -L "/root/.scripts/$cmd" ]; then
        ln -sf "/root/.scripts/$cmd" "/usr/local/bin/$cmd" 2>/dev/null || true
        chmod +x "/usr/local/bin/$cmd" 2>/dev/null || true
    elif [ -f "/root/.scripts/$cmd_py" ] && [ ! -L "/root/.scripts/$cmd_py" ]; then
        ln -sf "/root/.scripts/$cmd_py" "/usr/local/bin/$cmd" 2>/dev/null || true
        chmod +x "/usr/local/bin/$cmd" 2>/dev/null || true
    elif [ -f "/root/scripts/$cmd" ] && [ ! -L "/root/scripts/$cmd" ]; then
        ln -sf "/root/scripts/$cmd" "/usr/local/bin/$cmd" 2>/dev/null || true
        chmod +x "/usr/local/bin/$cmd" 2>/dev/null || true
    elif [ -f "/root/scripts/$cmd_py" ] && [ ! -L "/root/scripts/$cmd_py" ]; then
        ln -sf "/root/scripts/$cmd_py" "/usr/local/bin/$cmd" 2>/dev/null || true
        chmod +x "/usr/local/bin/$cmd" 2>/dev/null || true
    fi
done

# 2. Workspace repository scripts ($TARGET_DIR/scripts) take highest precedence
if [ -n "${TARGET_DIR:-}" ] && [ -d "$TARGET_DIR/scripts" ]; then
    echo "🔗 Linking developer tools from $TARGET_DIR/scripts to /usr/local/bin..."
    for cmd in ghls ghpr ghclone push-repo-env pull-repo-env create-db create-s3 create-app; do
        cmd_py="${cmd//-/_}.py"
        if [ -f "$TARGET_DIR/scripts/$cmd" ]; then
            ln -sf "$TARGET_DIR/scripts/$cmd" "/usr/local/bin/$cmd" 2>/dev/null || true
            chmod +x "/usr/local/bin/$cmd" 2>/dev/null || true
        elif [ -f "$TARGET_DIR/scripts/$cmd_py" ]; then
            ln -sf "$TARGET_DIR/scripts/$cmd_py" "/usr/local/bin/$cmd" 2>/dev/null || true
            chmod +x "/usr/local/bin/$cmd" 2>/dev/null || true
        fi
    done
fi

# Ensure developer CLI tools in /usr/local/bin are executable and symlinked
chmod +x /usr/local/bin/ghls /usr/local/bin/ghpr /usr/local/bin/ghclone /usr/local/bin/push-repo-env /usr/local/bin/pull-repo-env /usr/local/bin/create-db /usr/local/bin/create-s3 /usr/local/bin/create-app 2>/dev/null || true
ln -sf /usr/local/bin/push-repo-env /usr/local/bin/push_repo_env.py 2>/dev/null || true
ln -sf /usr/local/bin/pull-repo-env /usr/local/bin/pull_repo_env.py 2>/dev/null || true
ln -sf /usr/local/bin/create-db /usr/local/bin/create_db.py 2>/dev/null || true
ln -sf /usr/local/bin/create-s3 /usr/local/bin/create_s3.py 2>/dev/null || true
ln -sf /usr/local/bin/create-app /usr/local/bin/create_app.py 2>/dev/null || true

# Ensure convenience symlinks in /root/.scripts point to /usr/local/bin
mkdir -p /root/.scripts 2>/dev/null || true
for cmd in ghls ghpr ghclone push-repo-env pull-repo-env create-db create-s3 create-app; do
    if [ -f "/usr/local/bin/$cmd" ]; then
        if [ ! -e "/root/.scripts/$cmd" ] || [ -L "/root/.scripts/$cmd" ]; then
            target_real=$(realpath "/usr/local/bin/$cmd" 2>/dev/null || true)
            if [ "$target_real" != "/root/.scripts/$cmd" ]; then
                ln -sf "/usr/local/bin/$cmd" "/root/.scripts/$cmd" 2>/dev/null || true
            fi
        fi
    fi
done
ln -sf /usr/local/bin/push-repo-env /root/.scripts/push-repo-env 2>/dev/null || true
ln -sf /usr/local/bin/pull-repo-env /root/.scripts/pull-repo-env 2>/dev/null || true
ln -sf /usr/local/bin/create-db /root/.scripts/create-db 2>/dev/null || true
ln -sf /usr/local/bin/create-s3 /root/.scripts/create-s3 2>/dev/null || true
ln -sf /usr/local/bin/create-app /root/.scripts/create-app 2>/dev/null || true

run_startup_phase tooling

# 2. Decrypt / write environment keys if provided
if [ -n "${DOTENV_PRIVATE_KEY:-}" ]; then
    echo "DOTENV_PRIVATE_KEY=$DOTENV_PRIVATE_KEY" > .env.keys
fi

if [ "${ENABLE_MODAL:-}" = "1" ] || [ "${ENABLE_SOPS:-}" = "1" ] || [ "${ENABLE_T3:-}" = "1" ]; then
    if [ "${RESUME_SNAPSHOT:-0}" != "1" ]; then
        if [ -n "${AGE_PRIVATE_KEY:-}" ]; then
            mkdir -p ~/.config/sops/age
            echo "$AGE_PRIVATE_KEY" > ~/.config/sops/age/keys.txt
            chmod 600 ~/.config/sops/age/keys.txt
        fi

        setup_args=()
        if [ "${ENABLE_MODAL:-}" = "1" ]; then
            setup_args+=("--modal")
        fi
        if [ "${ENABLE_T3:-}" = "1" ]; then
            setup_args+=("--t3")
        fi

        setup_status=0
        SETUP_SCRIPT="/root/.scripts/setup.sh"
        [ ! -f "$SETUP_SCRIPT" ] && [ -f "/root/scripts/setup.sh" ] && SETUP_SCRIPT="/root/scripts/setup.sh"
        if [ ${#setup_args[@]} -gt 0 ] && [ -f "$SETUP_SCRIPT" ]; then
            echo "⚙️  Configuring tooling credentials..."
            bash "$SETUP_SCRIPT" "${setup_args[@]}" || setup_status=$?
        fi
    fi
fi

run_startup_phase credentials

# sshd builds a new PAM session with only /etc/environment, profile.d and ~/.bashrc. Persist the launch
# environment those sessions need without widening what the sandbox received. Secrets stay in root-only files.
python3 - <<'PY'
import base64
import os
import shlex
import sys
import tempfile
from pathlib import Path

HOME = Path(os.environ.get("HOME") or "/root")
ENV_FILE = Path("/etc/environment")
SESSION_ENV = Path("/etc/factory/session-env.sh")
PROFILE_FILE = Path("/etc/profile.d/zz-factory-session-env.sh")
BASHRC = HOME / ".bashrc"
CONFIG = (Path(os.environ["XDG_CONFIG_HOME"]).expanduser() if os.environ.get("XDG_CONFIG_HOME") else HOME / ".config") / "software-factory"
KNOWN_HOSTS = CONFIG / "known_hosts"
KEY_FILE = CONFIG / "factory_host_key"

SESSION_KEYS = (
    "ADMIN_SANDBOX", "FACTORY_GITHUB_TOKEN_URL", "FACTORY_GITHUB_CAPABILITY",
    "FACTORY_API_URL", "FACTORY_API_TOKEN", "FACTORY_CREDENTIAL_SOURCES",
    "FACTORY_PROVIDER_PLAN_B64", "RESOURCE_PLANE_DOMAIN", "RESOURCE_PLANE_ADMIN_TOKEN",
    "APPS_BASE_DOMAIN", "MODAL_SANDBOX_ENDPOINT_URL", "MODAL_SANDBOX_TUNNEL_DOMAIN",
    "MODAL_PROFILE", "AGE_RECIPIENT", "CLOUDFLARE_TUNNEL_TOKEN", "OPENCODE_GO_API_KEY",
    "FACTORY_OPENCODE_ACCOUNTS", "ANTIGRAVITY_TOKENS", "ANTIGRAVITY_CLIENT_ID",
    "ANTIGRAVITY_CLIENT_SECRET", "EXA_API_KEY", "CONTEXT7_API_KEY", "OPENCODE_ENV_PATH",
    "CODEX_HOME", "CLAUDE_CONFIG_DIR", "CODEX_PROFILE", "CLAUDE_PROFILE",
    "T3_USAGE_URL", "T3_USAGE_TOKEN", "T3_USAGE_WRITER_ID",
    "APP_NAME", "SANDBOX_NAME", "MODAL_APP_NAME", "MODAL_SANDBOX_ID", "MODAL_TASK_ID",
    "MODAL_REGION", "MODAL_IMAGE_ID", "T3_PUBLIC_URL", "T3_SSH_HOST",
    "PORT", "T3_PORT", "METRO_PORT", "XFCE_PORT", "TZ", "DEFAULT_TIMEZONE",
    "DEFAULT_GIT_NAME", "DEFAULT_GIT_EMAIL", "ENABLE_T3", "ENABLE_T3_PERSISTENCE",
    "ENABLE_BROWSER", "ENABLE_MODAL", "ENABLE_SOPS", "ENABLE_REACT_NATIVE", "ENABLE_XFCE",
    "ENABLE_DOCKER", "ENABLE_CLOUDFLARE", "FULL_CLONE", "NO_REPO", "IS_SANDBOX",
    "RESUME_SNAPSHOT",
)
HOSTS = {
    "FACTORY_HOST_SSH_HOST": ("FACTORY_HOST_SSH_HOST", "DEPLOYMENT_HOST_SSH_HOST", "RESOURCE_PLANE_SSH_HOST"),
    "FACTORY_HOST_SSH_USER": ("FACTORY_HOST_SSH_USER", "DEPLOYMENT_HOST_SSH_USER", "RESOURCE_PLANE_SSH_USER"),
    "FACTORY_HOST_SSH_PORT": ("FACTORY_HOST_SSH_PORT", "DEPLOYMENT_HOST_SSH_PORT", "RESOURCE_PLANE_SSH_PORT"),
}
KEY_NAMES = ("FACTORY_HOST_SSH_KEY", "DEPLOYMENT_HOST_SSH_KEY", "RESOURCE_PLANE_SSH_KEY")
PRIVATE_KEY_NAMES = ("FACTORY_HOST_SSH_PRIVATE_KEY", "RESOURCE_PLANE_SSH_PRIVATE_KEY")
PRIVATE_KEY_B64_NAMES = ("FACTORY_HOST_SSH_PRIVATE_KEY_B64", "RESOURCE_PLANE_SSH_PRIVATE_KEY_B64")
HOST_NAMES = tuple(name for group in (*HOSTS.values(), KEY_NAMES, PRIVATE_KEY_NAMES, PRIVATE_KEY_B64_NAMES) for name in group)
WORKSTATION_KEYS = (
    "WORKSTATION_KIND", "WORKSTATION_LABEL", "WORKSTATION_BACKEND", "WORKSTATION_ISOLATION",
    "WORKSTATION_PARENT_DEVICE", "WORKSTATION_DEVICE_ID", "WORKSTATION_SANDBOX_ID",
    "WORKSTATION_HOSTNAME", "WORKSTATION_REPOSITORY", "WORKSTATION_MANIFEST_VERSION",
    "WORKSTATION_MANIFEST_DIGEST", "WORKSTATION_PLAYWRIGHT_IMAGE", "WORKSTATION_CAPABILITIES",
    "WORKSTATION_UNKNOWN", "WORKSTATION_CONTEXT_FILE", "WORKSTATION_CONTEXT_MARKDOWN",
    "WORKSTATION_CPU_REQUEST", "WORKSTATION_CPU_LIMIT", "WORKSTATION_MEMORY_REQUEST_MIB",
    "WORKSTATION_MEMORY_LIMIT_MIB", "WORKSTATION_BURST", "WORKSTATION_SIZE",
    "WORKSTATION_ACCESS_FACTORY_HOST", "WORKSTATION_ACCESS_GITHUB",
)
CLEAR_KEYS = {
    "GH_REPO", "GH_ORG_NAME", "GH_TOKEN", "GITHUB_TOKEN", "STAGING_AGE_PRIVATE_KEY",
    "FACTORY_HOST_KNOWN_HOSTS", "FACTORY_PROVIDER_STAGE",
    "FACTORY_PROVIDER_STAGE_TOKEN", "VAULT_ENV_BUNDLE_B64", "VAULT_DOTENV_B64",
    "TARGET_GIT_AUTHOR_NAME", "TARGET_GIT_AUTHOR_EMAIL", "MODAL_TOKENS",
}

def write(path, text, mode, dir_mode=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    if dir_mode is not None:
        path.parent.chmod(dir_mode)
    fd, tmp = tempfile.mkstemp(prefix="." + path.name + "-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            out.write(text)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise

def remove(path):
    try:
        if path.is_symlink() or path.is_file():
            path.unlink()
    except OSError as exc:
        print(f"Warning: stale session file {path} could not be removed ({exc.strerror or type(exc).__name__}).", file=sys.stderr)

def first_value(names, strip=True):
    for name in names:
        value = os.environ.get(name, "")
        if isinstance(value, str) and value.strip():
            return value.strip() if strip else value
    return ""

def line_key(line):
    text = line.strip()
    if not text or text.startswith("#"):
        return None
    if text.startswith("export "):
        text = text[7:].lstrip()
    return text.split("=", 1)[0].strip() if "=" in text else None

def workspace_venv_dirs():
    dirs = []
    virtual_env = os.environ.get("VIRTUAL_ENV", "").strip()
    if virtual_env:
        dirs.append(str(Path(virtual_env) / "bin"))
    try:
        target = Path("/etc/workspace-target-dir").read_text(encoding="utf-8").strip()
    except OSError:
        target = ""
    if target:
        dirs.append(str(Path(target) / ".venv" / "bin"))
    dirs.append("/root/software-factory/.venv/bin")
    return list(dict.fromkeys(dirs))

try:
    wanted = {key: value for key, value in os.environ.items()
              if value and (key in SESSION_KEYS or key.startswith("WORKSTATION_"))}
    for canonical, names in HOSTS.items():
        value = first_value(names)
        if value:
            wanted[canonical] = value
    private_key = first_value(PRIVATE_KEY_NAMES, strip=False)
    if not private_key:
        encoded = first_value(PRIVATE_KEY_B64_NAMES)
        if encoded:
            try:
                private_key = base64.b64decode(encoded).decode("utf-8")
            except Exception:
                private_key = ""
    if private_key:
        write(KEY_FILE, private_key.replace("\r\n", "\n").rstrip() + "\n", 0o600, 0o700)
        wanted["FACTORY_HOST_SSH_KEY"] = str(KEY_FILE)
    else:
        remove(KEY_FILE)
        delivered_key = first_value(KEY_NAMES)
        if delivered_key:
            wanted["FACTORY_HOST_SSH_KEY"] = delivered_key
    pin = os.environ.get("FACTORY_HOST_KNOWN_HOSTS", "")
    if isinstance(pin, str) and pin.strip():
        pin_text = pin if pin.endswith("\n") else pin + "\n"
        write(KNOWN_HOSTS, pin_text, 0o600, 0o700)
        wanted["FACTORY_HOST_KNOWN_HOSTS"] = pin_text
    else:
        remove(KNOWN_HOSTS)
    clear = (set(CLEAR_KEYS) | set(SESSION_KEYS) | set(HOST_NAMES) | set(WORKSTATION_KEYS)) - set(wanted)
    lines = [
        "# Generated by Software Factory startup for SSH sessions; do not edit.\n",
        f"export BASH_ENV={shlex.quote(str(SESSION_ENV))}\n",
        *(f"export {name}={shlex.quote(wanted[name])}\n" for name in sorted(wanted)),
    ]
    if clear:
        lines.append("unset " + " ".join(sorted(clear)) + "\n")
    preferred_path = (
        "/opt/sf-worktree-bin", *workspace_venv_dirs(), "/opt/modal-env/bin",
        "/opt/opencode/bin", "/root/.opencode/bin", "/usr/local/bin", "/usr/local/sbin",
    )
    lines.extend([
        'if [ -z "${PATH:-}" ]; then PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin; fi\n',
        'for _factory_dir in ' + " ".join(shlex.quote(d) for d in reversed(preferred_path)) + '; do\n',
        '    case ":$PATH:" in\n',
        '        *":$_factory_dir:"*) ;;\n',
        '        *) PATH="$_factory_dir:$PATH" ;;\n',
        '    esac\n',
        'done\n',
        'unset _factory_dir\n',
        'export PATH\n',
    ])
    write(SESSION_ENV, "".join(lines), 0o600, 0o755)
    source = shlex.quote(str(SESSION_ENV))
    write(PROFILE_FILE, f"[ -r {source} ] && . {source}\n", 0o644, 0o755)
    source_line = f". {source}"
    existing = BASHRC.read_text(encoding="utf-8") if BASHRC.is_file() else ""
    fixed_keys = {"GH_REPO", "SOFTWARE_FACTORY_COMMIT", "SOFTWARE_FACTORY_COMMIT_SHORT",
                  "SOFTWARE_FACTORY_REF", "SOFTWARE_FACTORY_DIRTY"}
    kept = [line for line in existing.splitlines()
            if line.strip() != source_line and line_key(line) not in fixed_keys]
    body = "\n".join(kept)
    write(BASHRC, source_line + "\n" + (body + "\n" if body else ""), 0o644)

    managed = set(SESSION_KEYS) | set(HOST_NAMES) | set(WORKSTATION_KEYS) | CLEAR_KEYS | {"BASH_ENV", "PATH"}
    prefixes = ("WORKSTATION_", "SOFTWARE_FACTORY_", "FACTORY_", "GH_", "GITHUB_", "OPENCODE_")
    old_lines = ENV_FILE.read_text(encoding="utf-8").splitlines() if ENV_FILE.is_file() else []
    kept, existing_path = [], ""
    for line in old_lines:
        key = line_key(line)
        if key == "PATH":
            raw = line.split("=", 1)[1].strip()
            existing_path = raw[1:-1] if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'" else raw
            continue
        if key in managed or (key and key.startswith(prefixes)):
            continue
        kept.append(line)
    base_path = existing_path or "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/usr/games:/usr/local/games:/snap/bin"
    parts = [part for part in base_path.split(":") if part]
    for directory in reversed(preferred_path):
        if directory not in parts:
            parts.insert(0, directory)
    kept.extend([f"BASH_ENV={SESSION_ENV}", f'PATH="{":".join(parts)}"'])
    for name in sorted(wanted):
        value = wanted[name]
        if any(character in value for character in "\n\r\x00"):
            continue
        if "'" not in value:
            kept.append(f"{name}='{value}'")
        elif '"' not in value:
            kept.append(f'{name}="{value}"')
    write(ENV_FILE, "\n".join(kept) + "\n", 0o600)
except Exception as exc:
    print(f"Warning: session environment could not be updated ({type(exc).__name__}).", file=sys.stderr)
PY

# The sandbox never persists a broad GitHub token; Git uses the launch-scoped credential helper.

# Configure global Git identity if default or host identity is passed
GLOBAL_GIT_NAME="${DEFAULT_GIT_NAME:-${GIT_AUTHOR_NAME:-}}"
GLOBAL_GIT_EMAIL="${DEFAULT_GIT_EMAIL:-${GIT_AUTHOR_EMAIL:-}}"
if [ -n "$GLOBAL_GIT_NAME" ]; then
    git config --global user.name "$GLOBAL_GIT_NAME" 2>/dev/null || true
fi
if [ -n "$GLOBAL_GIT_EMAIL" ]; then
    git config --global user.email "$GLOBAL_GIT_EMAIL" 2>/dev/null || true
fi

# Register global Git hooks for worktree environment propagation
mkdir -p /root/.git-hooks 2>/dev/null || true
if [ -f /root/.git-hooks/post-checkout ]; then
    chmod +x /root/.git-hooks/post-checkout 2>/dev/null || true
fi
git config --global core.hooksPath /root/.git-hooks 2>/dev/null || true

# Host defaults live only in global Git config above; environment overrides would shadow repo-local identity.
unset GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL 2>/dev/null || true
grep -qxF "unset GH_REPO" ~/.bashrc 2>/dev/null || echo "unset GH_REPO" >> ~/.bashrc
unset GH_REPO 2>/dev/null || true

# -------------------------------------------------------------
# Software-Factory Provenance Tracking & Inspection Utility
# -------------------------------------------------------------
SF_COMMIT="${SOFTWARE_FACTORY_COMMIT:-unknown}"
SF_COMMIT_SHORT="${SOFTWARE_FACTORY_COMMIT_SHORT:-${SF_COMMIT:0:7}}"
SF_REF="${SOFTWARE_FACTORY_REF:-unknown}"
SF_DIRTY="${SOFTWARE_FACTORY_DIRTY:-0}"

export SOFTWARE_FACTORY_COMMIT="$SF_COMMIT"
export SOFTWARE_FACTORY_COMMIT_SHORT="$SF_COMMIT_SHORT"
export SOFTWARE_FACTORY_REF="$SF_REF"
export SOFTWARE_FACTORY_DIRTY="$SF_DIRTY"

# Only persist static exports to ~/.bashrc and /etc/environment if TARGET_DIR is NOT a software-factory checkout
IS_SOFTWARE_FACTORY_WORKSPACE=0
if [ -n "${TARGET_DIR:-}" ] && [ -e "$TARGET_DIR/.git" ]; then
    TARGET_REPO_NAME=$(basename "$TARGET_DIR" 2>/dev/null || true)
    if [ "$TARGET_REPO_NAME" = "software-factory" ] || [ -f "$TARGET_DIR/sandbox/provenance.py" ]; then
        IS_SOFTWARE_FACTORY_WORKSPACE=1
    fi
fi

if [ "$IS_SOFTWARE_FACTORY_WORKSPACE" -eq 0 ]; then
    for var in SOFTWARE_FACTORY_COMMIT SOFTWARE_FACTORY_COMMIT_SHORT SOFTWARE_FACTORY_REF SOFTWARE_FACTORY_DIRTY; do
        val="${!var}"
        grep -qxF "export $var=\"$val\"" ~/.bashrc 2>/dev/null || echo "export $var=\"$val\"" >> ~/.bashrc
        grep -qxF "$var=\"$val\"" /etc/environment 2>/dev/null || echo "$var=\"$val\"" >> /etc/environment
    done
fi

VERSION_FILE="/etc/software-factory-version.json"
NOW_ISO=$(date -u +"%Y-%m-%dT%H:%M:%SZ" 2>/dev/null || date)

python3 -c '
import json, os, sys

vfile = sys.argv[1]
commit = sys.argv[2]
commit_short = sys.argv[3]
ref = sys.argv[4]
dirty = sys.argv[5]
now = sys.argv[6]
is_snapshot = (sys.argv[7] == "1")
target_dir = sys.argv[8] if len(sys.argv) > 8 else ""

data = {}
if os.path.exists(vfile):
    try:
        with open(vfile, "r") as f:
            data = json.load(f)
    except Exception:
        data = {}

if target_dir:
    data["target_dir"] = target_dir

if is_snapshot or data.get("commit"):
    origin = data.get("origin_commit") or data.get("commit") or "unknown"
    data["origin_commit"] = origin
    data["resumed_commit"] = commit
    data["resumed_commit_short"] = commit_short
    data["resumed_ref"] = ref
    data["resumed_dirty"] = dirty
    data["resumed_at"] = now
else:
    data["commit"] = commit
    data["commit_short"] = commit_short
    data["ref"] = ref
    data["dirty"] = dirty
    data["launched_at"] = now

try:
    with open(vfile, "w") as f:
        json.dump(data, f, indent=2)
    os.chmod(vfile, 0o644)
except Exception as e:
    print(f"Warning: Failed to write {vfile}: {e}", file=sys.stderr)
' "$VERSION_FILE" "$SF_COMMIT" "$SF_COMMIT_SHORT" "$SF_REF" "$SF_DIRTY" "$NOW_ISO" "${RESUME_SNAPSHOT:-0}" "$TARGET_DIR" || true

if [ "${setup_status:-0}" -ne 0 ]; then
    echo "ERROR: ${SETUP_SCRIPT:-/root/.scripts/setup.sh} failed to execute (exit code: $setup_status)." >&2
    exit "$setup_status"
fi

# Allocate swap space if requested (VM Sandbox only, e.g. SWAP_GB > 0)
if [ -n "${SWAP_GB:-}" ] && [ "$SWAP_GB" -gt 0 ] 2>/dev/null; then
    if ! swapon --show | grep -q '/swapfile'; then
        echo "Allocating ${SWAP_GB} GB swapfile..."
        fallocate -l "${SWAP_GB}G" /swapfile 2>/dev/null || dd if=/dev/zero of=/swapfile bs=1M count=$((SWAP_GB * 1024))
        chmod 600 /swapfile
        mkswap /swapfile
        swapon /swapfile
    fi
fi

# 3. Install dependencies if package manifest exists
if [ "${RESUME_SNAPSHOT:-0}" != "1" ]; then
    # Node dependency installation is always attempted. Python virtualenv and
    # requirements installation remains gated on --modal, as
    # ADR 0006 requires; the shared repo-bootstrap declaration owns both command
    # sets, and a gated install failure aborts startup rather than being ignored.
    BOOTSTRAP_ARGS=(--directory "$TARGET_DIR")
    if [ "${ENABLE_MODAL:-}" = "1" ]; then
        BOOTSTRAP_ARGS+=(--include python)
        echo "📦 Installing Node and Python repository dependencies from the shared declaration..."
    else
        echo "📦 Installing Node repository dependencies from the shared declaration..."
    fi
    repo-bootstrap "${BOOTSTRAP_ARGS[@]}"
else
    echo "♻️  Resuming from filesystem snapshot: skipping git clone and package installation."
fi

# 4. Keep the sandbox alive for interaction via modal shell / ssh, or run the
#    OpenCode server when requested.
echo "🏝️  Sandbox Ready!"
run_startup_phase services
cleanup_t3() {
    if [ "${ENABLE_T3_PERSISTENCE:-0}" = "1" ] && [ -x "/usr/local/bin/t3-usage-sync" ] && [ -d "/root/.t3-storage" ]; then
        /usr/local/bin/t3-usage-sync sync 2>/dev/null || true
    fi
}
trap cleanup_t3 EXIT SIGTERM

exec sleep infinity
