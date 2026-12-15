# sshd builds a clean environment for login sessions, so image-level PATH alone
# does not reach interactive shells.
if [ "${ENABLE_T3:-}" = "1" ]; then
    grep -qxF 'export PATH="/root/.opencode/bin:/usr/local/bin:$PATH"' ~/.bashrc 2>/dev/null || echo 'export PATH="/root/.opencode/bin:/usr/local/bin:$PATH"' >> ~/.bashrc
    # Keep Antigravity's self-updater from replacing T3's checksum-managed CLI binary.
    export AGY_CLI_DISABLE_AUTO_UPDATE=true
    grep -qxF 'export AGY_CLI_DISABLE_AUTO_UPDATE=true' ~/.bashrc 2>/dev/null || \
        echo 'export AGY_CLI_DISABLE_AUTO_UPDATE=true' >> ~/.bashrc
    if [ -x /usr/local/bin/codexprofile ] && command -v codex >/dev/null 2>&1; then
        export CODEX_RUNTIME_INSTALLED=1
        python3 - <<'PYPROFILE'
import json
import os
from pathlib import Path

keys = ("CODEX_PROFILE", "CODEX_HOME")
path = Path("/dev/shm/codexprofile.json")
path.parent.mkdir(parents=True, exist_ok=True)
with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as output:
    json.dump({key: os.environ[key] for key in keys if os.environ.get(key)}, output)
PYPROFILE
        : > /etc/profile.d/codex-profile.sh
        if [ -n "${CODEX_PROFILE:-}" ]; then
            chmod 700 -- "$CODEX_HOME"
            printf 'export CODEX_HOME=%q CODEX_PROFILE=%q\n' "$CODEX_HOME" "$CODEX_PROFILE" > /etc/profile.d/codex-profile.sh
            grep -qxF '. /etc/profile.d/codex-profile.sh' ~/.bashrc 2>/dev/null || \
                echo '. /etc/profile.d/codex-profile.sh' >> ~/.bashrc
        fi
    fi
    if [ -x /usr/local/bin/claudeprofile ] && command -v claude >/dev/null 2>&1; then
        export CLAUDE_RUNTIME_INSTALLED=1
        python3 - <<'PYCLAUDEPROFILE'
import json
import os
from pathlib import Path

keys = ("CLAUDE_PROFILE", "CLAUDE_CONFIG_DIR")
path = Path("/dev/shm/claudeprofile.json")
with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as output:
    json.dump({key: os.environ[key] for key in keys if os.environ.get(key)}, output)
PYCLAUDEPROFILE
        : > /etc/profile.d/claude-profile.sh
        if [ -n "${CLAUDE_PROFILE:-}" ]; then
            chmod 700 -- "$CLAUDE_CONFIG_DIR"
            printf 'export CLAUDE_CONFIG_DIR=%q CLAUDE_PROFILE=%q\n' "$CLAUDE_CONFIG_DIR" "$CLAUDE_PROFILE" > /etc/profile.d/claude-profile.sh
            grep -qxF '. /etc/profile.d/claude-profile.sh' ~/.bashrc 2>/dev/null || \
                echo '. /etc/profile.d/claude-profile.sh' >> ~/.bashrc
        fi
    fi
    # Allow Chrome headless shell to run unsandboxed inside root container
    export T3CODE_SERVER_BROWSER_SANDBOX=0
    grep -qxF 'export T3CODE_SERVER_BROWSER_SANDBOX=0' /etc/environment 2>/dev/null || echo 'export T3CODE_SERVER_BROWSER_SANDBOX=0' >> /etc/environment
    grep -qxF 'export T3CODE_SERVER_BROWSER_SANDBOX=0' ~/.bashrc 2>/dev/null || echo 'export T3CODE_SERVER_BROWSER_SANDBOX=0' >> ~/.bashrc
fi

