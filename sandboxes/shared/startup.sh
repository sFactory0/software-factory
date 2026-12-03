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
        if [ -z "${GH_TOKEN:-}" ]; then
            echo "ERROR: GH_TOKEN is not set in environment." >&2
            exit 1
        fi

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
                GIT_ASKPASS=echo git clone --quiet --branch "$BRANCH" --single-branch \
                    "https://oauth2:${GH_TOKEN}@github.com/${GH_REPO}.git" "$TARGET_DIR"
            else
                GIT_ASKPASS=echo git clone --quiet --depth 50 --branch "$BRANCH" --single-branch \
                    "https://oauth2:${GH_TOKEN}@github.com/${GH_REPO}.git" "$TARGET_DIR"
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

# Export GH_TOKEN and GH_ORG_NAME to shell environment if present
if [ -n "${GH_TOKEN:-}" ]; then
    export GH_TOKEN
    grep -qxF "export GH_TOKEN=\"$GH_TOKEN\"" ~/.bashrc 2>/dev/null || echo "export GH_TOKEN=\"$GH_TOKEN\"" >> ~/.bashrc
    grep -qxF "GH_TOKEN=\"$GH_TOKEN\"" /etc/environment 2>/dev/null || echo "GH_TOKEN=\"$GH_TOKEN\"" >> /etc/environment
fi
if [ -n "${GH_ORG_NAME:-}" ]; then
    export GH_ORG_NAME
    grep -qxF "export GH_ORG_NAME=\"$GH_ORG_NAME\"" ~/.bashrc 2>/dev/null || echo "export GH_ORG_NAME=\"$GH_ORG_NAME\"" >> ~/.bashrc
    grep -qxF "GH_ORG_NAME=\"$GH_ORG_NAME\"" /etc/environment 2>/dev/null || echo "GH_ORG_NAME=\"$GH_ORG_NAME\"" >> /etc/environment
fi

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

# Export host Git identity if passed
if [ -n "${GIT_AUTHOR_NAME:-${DEFAULT_GIT_NAME:-}}" ]; then
    GIT_AUTHOR_NAME="${GIT_AUTHOR_NAME:-$DEFAULT_GIT_NAME}"
    export GIT_AUTHOR_NAME
    export GIT_COMMITTER_NAME="${GIT_COMMITTER_NAME:-$GIT_AUTHOR_NAME}"
    grep -qxF "export GIT_AUTHOR_NAME=\"$GIT_AUTHOR_NAME\"" ~/.bashrc 2>/dev/null || echo "export GIT_AUTHOR_NAME=\"$GIT_AUTHOR_NAME\"" >> ~/.bashrc
    grep -qxF "export GIT_COMMITTER_NAME=\"$GIT_COMMITTER_NAME\"" ~/.bashrc 2>/dev/null || echo "export GIT_COMMITTER_NAME=\"$GIT_COMMITTER_NAME\"" >> ~/.bashrc
    grep -qxF "GIT_AUTHOR_NAME=\"$GIT_AUTHOR_NAME\"" /etc/environment 2>/dev/null || echo "GIT_AUTHOR_NAME=\"$GIT_AUTHOR_NAME\"" >> /etc/environment
    grep -qxF "GIT_COMMITTER_NAME=\"$GIT_COMMITTER_NAME\"" /etc/environment 2>/dev/null || echo "GIT_COMMITTER_NAME=\"$GIT_COMMITTER_NAME\"" >> /etc/environment
fi
if [ -n "${GIT_AUTHOR_EMAIL:-${DEFAULT_GIT_EMAIL:-}}" ]; then
    GIT_AUTHOR_EMAIL="${GIT_AUTHOR_EMAIL:-$DEFAULT_GIT_EMAIL}"
    export GIT_AUTHOR_EMAIL
    export GIT_COMMITTER_EMAIL="${GIT_COMMITTER_EMAIL:-$GIT_AUTHOR_EMAIL}"
    grep -qxF "export GIT_AUTHOR_EMAIL=\"$GIT_AUTHOR_EMAIL\"" ~/.bashrc 2>/dev/null || echo "export GIT_AUTHOR_EMAIL=\"$GIT_AUTHOR_EMAIL\"" >> ~/.bashrc
    grep -qxF "export GIT_COMMITTER_EMAIL=\"$GIT_COMMITTER_EMAIL\"" ~/.bashrc 2>/dev/null || echo "export GIT_COMMITTER_EMAIL=\"$GIT_COMMITTER_EMAIL\"" >> ~/.bashrc
    grep -qxF "GIT_AUTHOR_EMAIL=\"$GIT_AUTHOR_EMAIL\"" /etc/environment 2>/dev/null || echo "GIT_AUTHOR_EMAIL=\"$GIT_AUTHOR_EMAIL\"" >> /etc/environment
    grep -qxF "GIT_COMMITTER_EMAIL=\"$GIT_COMMITTER_EMAIL\"" /etc/environment 2>/dev/null || echo "GIT_COMMITTER_EMAIL=\"$GIT_COMMITTER_EMAIL\"" >> /etc/environment
fi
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
if target_dir:
    data["target_dir"] = target_dir

data = {}
if os.path.exists(vfile):
    try:
        with open(vfile, "r") as f:
            data = json.load(f)
    except Exception:
        data = {}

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
' "$VERSION_FILE" "$SF_COMMIT" "$SF_COMMIT_SHORT" "$SF_REF" "$SF_DIRTY" "$NOW_ISO" "${RESUME_SNAPSHOT:-0}" "$TARGET_DIR" 2>/dev/null || true

cat << 'EOF' > /usr/local/bin/check-software-factory
#!/usr/bin/env bash
ORG="${GH_ORG_NAME:-}"
REPO="software-factory"
VFILE="/etc/software-factory-version.json"

echo "=== Software-Factory Provenance ==="
if [ -f "$VFILE" ]; then
    cat "$VFILE"
else
    echo "Commit:       ${SOFTWARE_FACTORY_COMMIT:-unknown}"
    echo "Short SHA:    ${SOFTWARE_FACTORY_COMMIT_SHORT:-unknown}"
    echo "Ref:          ${SOFTWARE_FACTORY_REF:-unknown}"
    echo "Dirty State:  ${SOFTWARE_FACTORY_DIRTY:-0}"
fi

COMMIT="${SOFTWARE_FACTORY_COMMIT:-}"
if [ -z "$COMMIT" ] || [ "$COMMIT" = "unknown" ]; then
    if [ -f "$VFILE" ]; then
        COMMIT=$(python3 -c "import json; d=json.load(open('$VFILE')); print(d.get('resumed_commit') or d.get('commit') or '')" 2>/dev/null || true)
    fi
fi

echo ""
echo "=== GitHub Comparison URL ==="
if [ -z "$ORG" ]; then
    echo "Comparison URL unavailable (GH_ORG_NAME is not set)."
elif [ -n "$COMMIT" ] && [ "$COMMIT" != "unknown" ]; then
    echo "Diff against main:"
    echo "https://github.com/${ORG}/${REPO}/compare/${COMMIT}...main"
else
    echo "Commit SHA unknown; comparison URL unavailable."
fi
EOF
chmod +x /usr/local/bin/check-software-factory 2>/dev/null || true
ln -sf /usr/local/bin/check-software-factory /usr/local/bin/check-sf 2>/dev/null || true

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
    # Node sizes its default heap from the VM's initial RAM, which can be much
    # smaller than Modal's burst limit. Keep this override local to installation.
    INSTALL_NODE_OPTIONS="--max-old-space-size=4096${NODE_OPTIONS:+ $NODE_OPTIONS}"
    if [ -f "pnpm-lock.yaml" ]; then
        NODE_OPTIONS="$INSTALL_NODE_OPTIONS" pnpm install
    elif [ -f "package.json" ]; then
        NODE_OPTIONS="$INSTALL_NODE_OPTIONS" npm install
    fi

    if [ "${ENABLE_MODAL:-}" = "1" ] && [ -f "requirements.txt" ]; then
        echo "📦 Installing Python dependencies from requirements.txt into .venv..."
        uv pip install --python "$TARGET_DIR/.venv/bin/python" -r requirements.txt
    fi
else
    echo "♻️  Resuming from filesystem snapshot: skipping git clone and package installation."
fi

# 4. Keep the sandbox alive for interaction via modal shell / ssh, or run the
#    OpenCode server when requested.
echo "🏝️  Sandbox Ready!"
run_startup_phase services
cleanup_t3() {
    if [ -x "/usr/local/bin/t3-usage-sync" ] && [ -d "/root/.t3-storage" ]; then
        /usr/local/bin/t3-usage-sync sync 2>/dev/null || true
    fi
}
trap cleanup_t3 EXIT SIGTERM

exec sleep infinity
