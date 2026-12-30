"""Proof that the optional blocks in `shared/startup.d/` match their monolithic startup baseline
(ADR 0150 decision 5, ADR 0148 decision 7).

`fixtures/startup/startup_monolithic.sh.txt` is the monolithic startup baseline from before the split, with the S6
Staging Key addition applied to its SOPS block. Historical Filesystem Snapshots still run a script like it. The split
is mechanical: every moved block sits verbatim in exactly one stage file, and the main script is the baseline minus
those blocks, plus the dispatch header and one `run_startup_phase` line per phase.

Changes made after the split are recorded in POST_SPLIT_DELTAS, and CURRENT is the baseline with those deltas applied.
OLD stays frozen as the historical record; the split-shape checks compare against CURRENT (ADR 0150, post-split amendment)."""

from pathlib import Path

from startup_support import DISPATCH_LINE, HEADER_BEGIN, HEADER_END, inline_stages, inlined_startup_text

from sandbox.launch_options import STARTUP_PHASES, startup_stage_files, startup_stages

SANDBOXES = Path(__file__).resolve().parents[2]
OLD = (SANDBOXES / "tests" / "fixtures" / "startup" / "startup_monolithic.sh.txt").read_text(encoding="utf-8")
MAIN = (SANDBOXES / "shared" / "startup.sh").read_text(encoding="utf-8")
SESSION_ENV_BLOCK = (SANDBOXES / "tests" / "fixtures" / "startup" / "session_env_block.txt").read_text(encoding="utf-8")
USAGE_GRANT = (
    "# T3 Code 0.1.15 scans provider transcripts only once the instance has usage access. The Factory collects this\n"
    "# usage (ADR 0156), so grant it unless the operator has already denied it in T3 Code.\n"
    "for _usage_instance in (\"claudeAgent\", \"codex\"):\n"
    "    _entry = settings[\"providerInstances\"].get(_usage_instance)\n"
    "    if isinstance(_entry, dict) and _entry.get(\"usageAccess\") != \"denied\":\n"
    "        _entry[\"usageAccess\"] = \"allowed\"\n"
    "\n"
)
PROVENANCE_TARGET_DIR = (
    'is_snapshot = (sys.argv[7] == "1")\n'
    'target_dir = sys.argv[8] if len(sys.argv) > 8 else ""\n'
    'if target_dir:\n'
    '    data["target_dir"] = target_dir\n'
    '\n'
    'data = {}\n'
    'if os.path.exists(vfile):\n'
    '    try:\n'
    '        with open(vfile, "r") as f:\n'
    '            data = json.load(f)\n'
    '    except Exception:\n'
    '        data = {}\n',
    'is_snapshot = (sys.argv[7] == "1")\n'
    'target_dir = sys.argv[8] if len(sys.argv) > 8 else ""\n'
    '\n'
    'data = {}\n'
    'if os.path.exists(vfile):\n'
    '    try:\n'
    '        with open(vfile, "r") as f:\n'
    '            data = json.load(f)\n'
    '    except Exception:\n'
    '        data = {}\n'
    '\n'
    'if target_dir:\n'
    '    data["target_dir"] = target_dir\n',
)
PROVENANCE_WRITER_CALL = (
    '    print(f"Warning: Failed to write {vfile}: {e}", file=sys.stderr)\n'
    '\' "$VERSION_FILE" "$SF_COMMIT" "$SF_COMMIT_SHORT" "$SF_REF" "$SF_DIRTY" "$NOW_ISO" "${RESUME_SNAPSHOT:-0}" "$TARGET_DIR" 2>/dev/null || true\n'
    '\n'
    'cat << \'EOF\' > /usr/local/bin/check-software-factory\n'
    '#!/usr/bin/env bash\n'
    'ORG="${GH_ORG_NAME:-}"\n'
    'REPO="software-factory"\n'
    'VFILE="/etc/software-factory-version.json"\n'
    '\n'
    'echo "=== Software-Factory Provenance ==="\n'
    'if [ -f "$VFILE" ]; then\n'
    '    cat "$VFILE"\n'
    'else\n'
    '    echo "Commit:       ${SOFTWARE_FACTORY_COMMIT:-unknown}"\n'
    '    echo "Short SHA:    ${SOFTWARE_FACTORY_COMMIT_SHORT:-unknown}"\n'
    '    echo "Ref:          ${SOFTWARE_FACTORY_REF:-unknown}"\n'
    '    echo "Dirty State:  ${SOFTWARE_FACTORY_DIRTY:-0}"\n'
    'fi\n'
    '\n'
    'COMMIT="${SOFTWARE_FACTORY_COMMIT:-}"\n'
    'if [ -z "$COMMIT" ] || [ "$COMMIT" = "unknown" ]; then\n'
    '    if [ -f "$VFILE" ]; then\n'
    '        COMMIT=$(python3 -c "import json; d=json.load(open(\'$VFILE\')); print(d.get(\'resumed_commit\') or d.get(\'commit\') or \'\')" 2>/dev/null || true)\n'
    '    fi\n'
    'fi\n'
    '\n'
    'echo ""\n'
    'echo "=== GitHub Comparison URL ==="\n'
    'if [ -z "$ORG" ]; then\n'
    '    echo "Comparison URL unavailable (GH_ORG_NAME is not set)."\n'
    'elif [ -n "$COMMIT" ] && [ "$COMMIT" != "unknown" ]; then\n'
    '    echo "Diff against main:"\n'
    '    echo "https://github.com/${ORG}/${REPO}/compare/${COMMIT}...main"\n'
    'else\n'
    '    echo "Commit SHA unknown; comparison URL unavailable."\n'
    'fi\n'
    'EOF\n'
    'chmod +x /usr/local/bin/check-software-factory 2>/dev/null || true\n'
    'ln -sf /usr/local/bin/check-software-factory /usr/local/bin/check-sf 2>/dev/null || true\n'
    '\n',
    '    print(f"Warning: Failed to write {vfile}: {e}", file=sys.stderr)\n'
    '\' "$VERSION_FILE" "$SF_COMMIT" "$SF_COMMIT_SHORT" "$SF_REF" "$SF_DIRTY" "$NOW_ISO" "${RESUME_SNAPSHOT:-0}" "$TARGET_DIR" || true\n'
    '\n',
)
CHECK_MODAL = (
    '    # Install on-demand inspection utility\n'
    '    cat << EOF > /usr/local/bin/check-modal\n'
    '#!/usr/bin/env bash\n'
    'echo "=== Python ===" && "$VENV_DIR/bin/python3" --version\n'
    'echo "=== Pip ===" && "$VENV_DIR/bin/pip" --version\n'
    'echo "=== Virtual Environment ===" && echo "VIRTUAL_ENV: \\${VIRTUAL_ENV:-$VENV_DIR}"\n'
    'echo "=== Modal CLI ===" && "$VENV_DIR/bin/modal" --version\n'
    'echo "=== Modal Profile ===" && ("$VENV_DIR/bin/modal" profile current 2>/dev/null || echo "Configured at ~/.modal.toml")\n'
    'echo "=== Installed Packages in .venv ===" && "$VENV_DIR/bin/pip" list\n'
    'EOF\n'
    '    chmod +x /usr/local/bin/check-modal 2>/dev/null || true\n'
    '    ln -sf /usr/local/bin/check-modal /usr/local/bin/check-python\n',
    '    # Inspect the environment the current worktree selects, not the main checkout\'s venv.\n'
    '    cat << \'EOF\' > /usr/local/bin/check-modal\n'
    '#!/usr/bin/env bash\n'
    'if [ -x /usr/local/bin/check-software-factory ]; then\n'
    '    exec /usr/local/bin/check-software-factory --python\n'
    'fi\n'
    'echo "check-modal: /usr/local/bin/check-software-factory is missing; relaunch from an image that includes the context report." >&2\n'
    'exit 1\n'
    'EOF\n'
    '    chmod +x /usr/local/bin/check-modal 2>/dev/null || true\n'
    '    ln -sf /usr/local/bin/check-modal /usr/local/bin/check-python\n',
)
PROVIDER_PLAN = (
    "    # Pre-authenticate Antigravity and OpenCode providers in T3 Code\n    python3 -c '\n",
    "    # New launches carry a secret-free Provider Plan and use the shared interpreter. Older\n"
    "    # snapshots and pinned images have no plan, so they keep the inline fallback below.\n"
    "    if [ -n \"${FACTORY_PROVIDER_PLAN_B64:-}\" ] && command -v factory-provider-setup >/dev/null 2>&1; then\n"
    "        factory-provider-setup\n"
    "    else\n"
    "        # Pre-authenticate Antigravity and OpenCode providers in T3 Code\n"
    "        python3 -c '\n",
)
PROVIDER_PLAN_END = (
    'print("✨ Pre-authenticated Antigravity providers in T3 Code")\n\' 2>/dev/null || true\n',
    'print("✨ Pre-authenticated Antigravity providers in T3 Code")\n\' 2>/dev/null || true\n    fi\n',
)
HOST_GIT_IDENTITY_EXPORT = (
    r'''# Export host Git identity if passed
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
''',
    '# Host defaults live only in global Git config above; environment overrides would shadow repo-local identity.\n'
    'unset GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL 2>/dev/null || true\n',
)
POST_SPLIT_DELTAS = [
    # The Antigravity CLI pin moved to 1.5.29 after the split; the stage file reports the version.
    ('"version": "1.5.15",', '"version": "1.5.29",'),
    PROVIDER_PLAN,
    PROVIDER_PLAN_END,
    ('import hashlib, json, os, re\n', 'import base64, hashlib, json, os, re\n'),
    # Issue #1130: the inline fallback gates Codex and Claude on an attached Sign-in, not runtime install alone.
    (
        'if "claudeAgent" not in settings["providerInstances"]:\n    settings["providerInstances"]["claudeAgent"] = {\n        "driver": "claudeAgent",\n        "enabled": bool(os.environ.get("CLAUDE_RUNTIME_INSTALLED"))\n    }\nif os.environ.get("CLAUDE_RUNTIME_INSTALLED"):\n    settings["providerInstances"]["claudeAgent"]["enabled"] = True\n    if os.environ.get("CLAUDE_CONFIG_DIR"):\n        settings["providerInstances"]["claudeAgent"]["homePath"] = os.environ["CLAUDE_CONFIG_DIR"]\n    elif settings["providerInstances"]["claudeAgent"].get("homePath") == "/root/.claude-profile":\n        settings["providerInstances"]["claudeAgent"].pop("homePath")\nif "codex" not in settings["providerInstances"]:\n    settings["providerInstances"]["codex"] = {\n        "driver": "codex",\n        "enabled": bool(os.environ.get("CODEX_RUNTIME_INSTALLED"))\n    }\n\nif bool(os.environ.get("CODEX_RUNTIME_INSTALLED")):\n    settings["providerInstances"]["codex"]["enabled"] = True\n',
        'def _runtime_attached(provider, profile_env, home_env):\n    plan_raw = os.environ.get("FACTORY_PROVIDER_PLAN_B64", "").strip()\n    if plan_raw:\n        try:\n            plan = json.loads(base64.b64decode(plan_raw))\n            entry = (plan.get("providers") or {}).get(provider)\n            if isinstance(entry, dict) and "enabled" in entry:\n                return bool(entry.get("enabled"))\n        except Exception:\n            pass\n    return bool(os.environ.get(profile_env) or os.environ.get(home_env))\n\nclaude_enabled = bool(os.environ.get("CLAUDE_RUNTIME_INSTALLED")) and _runtime_attached("claude", "CLAUDE_PROFILE", "CLAUDE_CONFIG_DIR")\nif "claudeAgent" not in settings["providerInstances"]:\n    settings["providerInstances"]["claudeAgent"] = {\n        "driver": "claudeAgent",\n        "enabled": claude_enabled\n    }\nsettings["providerInstances"]["claudeAgent"]["enabled"] = claude_enabled\nif os.environ.get("CLAUDE_RUNTIME_INSTALLED"):\n    if os.environ.get("CLAUDE_CONFIG_DIR"):\n        settings["providerInstances"]["claudeAgent"]["homePath"] = os.environ["CLAUDE_CONFIG_DIR"]\n    elif settings["providerInstances"]["claudeAgent"].get("homePath") == "/root/.claude-profile":\n        settings["providerInstances"]["claudeAgent"].pop("homePath")\ncodex_enabled = bool(os.environ.get("CODEX_RUNTIME_INSTALLED")) and _runtime_attached("codex", "CODEX_PROFILE", "CODEX_HOME")\nif "codex" not in settings["providerInstances"]:\n    settings["providerInstances"]["codex"] = {\n        "driver": "codex",\n        "enabled": codex_enabled\n    }\nsettings["providerInstances"]["codex"]["enabled"] = codex_enabled\nfor _instance_id, _instance in settings["providerInstances"].items():\n    if isinstance(_instance, dict) and _instance.get("driver") in ("codex", "claudeAgent") and _instance_id not in ("codex", "claudeAgent"):\n        _instance["enabled"] = False\n',
    ),
    ('factory_defaults_path = "/run/factory/t3-defaults.json"\n',
     USAGE_GRANT + 'factory_defaults_path = "/run/factory/t3-defaults.json"\n'),
    # Issue #1130: hide disabled Codex/Claude favorites in inline fallback startup too.
    (
        '# Defaults only fill what is unset, so a value already saved in settings.json survives a restart or restore.\nfor key, value in factory_defaults.items():\n    if not settings.get(key):\n        settings[key] = value\n\nif writing_model_entry:\n',
        '# Defaults only fill what is unset, so a value already saved in settings.json survives a restart or restore.\nfor key, value in factory_defaults.items():\n    if not settings.get(key):\n        settings[key] = value\n\n# T3 Code 0.1.15 Favorites view lists saved favorites even for disabled instances; drop them.\n_disabled_runtime = {\n    _name for _name, _entry in settings["providerInstances"].items()\n    if isinstance(_entry, dict) and _entry.get("driver") in ("codex", "claudeAgent") and not _entry.get("enabled")\n}\nif isinstance(settings.get("favorites"), list):\n    settings["favorites"] = [\n        _favorite for _favorite in settings["favorites"]\n        if not (isinstance(_favorite, dict) and _favorite.get("provider") in _disabled_runtime)\n    ]\n\nif writing_model_entry:\n',
    ),
    PROVENANCE_TARGET_DIR,
    PROVENANCE_WRITER_CALL,
    CHECK_MODAL,
    # ADR 0208: a project sandbox receives no age key, so the SOPS stage says a key file is kept only when one exists.
    ('    echo "🔐 SOPS credentials retained in sandbox (~/.config/sops/age/keys.txt)."\n',
     '    if [ -s ~/.config/sops/age/keys.txt ]; then\n'
     '        echo "🔐 SOPS credentials retained in sandbox (~/.config/sops/age/keys.txt)."\n'
     '    else\n'
     '        echo "🔐 SOPS enabled, but this sandbox holds no age key file: only Admin Sandboxes receive the age private key."\n'
     '    fi\n'),
    # ADR 0214: Sign-in status endpoints are retired, so the profile scripts carry no status URL or token.
    ('keys = ("CODEX_PROFILE", "CODEX_HOME", "CODEX_STATUS_URL", "CODEX_STATUS_TOKEN")\n',
     'keys = ("CODEX_PROFILE", "CODEX_HOME")\n'),
    ('        unset CODEX_STATUS_TOKEN CODEX_STATUS_URL\n', ''),
    ('keys = ("CLAUDE_PROFILE", "CLAUDE_CONFIG_DIR", "CLAUDE_STATUS_URL", "CLAUDE_STATUS_TOKEN")\n',
     'keys = ("CLAUDE_PROFILE", "CLAUDE_CONFIG_DIR")\n'),
    ('        unset CLAUDE_STATUS_TOKEN CLAUDE_STATUS_URL\n', ''),
    # ADR 0222: sandboxes use the launch-scoped GitHub credential helper instead of a broad GH_TOKEN.
    (
        '''        if [ -z "${GH_TOKEN:-}" ]; then
            echo "ERROR: GH_TOKEN is not set in environment." >&2
            exit 1
        fi

''',
        "",
    ),
    (
        '''            if [ "${FULL_CLONE:-0}" = "1" ]; then
                GIT_ASKPASS=echo git clone --quiet --branch "$BRANCH" --single-branch \\
                    "https://oauth2:${GH_TOKEN}@github.com/${GH_REPO}.git" "$TARGET_DIR"
            else
                GIT_ASKPASS=echo git clone --quiet --depth 50 --branch "$BRANCH" --single-branch \\
                    "https://oauth2:${GH_TOKEN}@github.com/${GH_REPO}.git" "$TARGET_DIR"
            fi
''',
        '''            if [ "${FULL_CLONE:-0}" = "1" ]; then
                GIT_TERMINAL_PROMPT=0 git clone --quiet --branch "$BRANCH" --single-branch \\
                    "https://github.com/${GH_REPO}.git" "$TARGET_DIR"
            else
                GIT_TERMINAL_PROMPT=0 git clone --quiet --depth 50 --branch "$BRANCH" --single-branch \\
                    "https://github.com/${GH_REPO}.git" "$TARGET_DIR"
            fi
''',
    ),
    (
        '''# Export GH_TOKEN and GH_ORG_NAME to shell environment if present
if [ -n "${GH_TOKEN:-}" ]; then
    export GH_TOKEN
    grep -qxF "export GH_TOKEN=\\"$GH_TOKEN\\"" ~/.bashrc 2>/dev/null || echo "export GH_TOKEN=\\"$GH_TOKEN\\"" >> ~/.bashrc
    grep -qxF "GH_TOKEN=\\"$GH_TOKEN\\"" /etc/environment 2>/dev/null || echo "GH_TOKEN=\\"$GH_TOKEN\\"" >> /etc/environment
fi
if [ -n "${GH_ORG_NAME:-}" ]; then
    export GH_ORG_NAME
    grep -qxF "export GH_ORG_NAME=\\"$GH_ORG_NAME\\"" ~/.bashrc 2>/dev/null || echo "export GH_ORG_NAME=\\"$GH_ORG_NAME\\"" >> ~/.bashrc
    grep -qxF "GH_ORG_NAME=\\"$GH_ORG_NAME\\"" /etc/environment 2>/dev/null || echo "GH_ORG_NAME=\\"$GH_ORG_NAME\\"" >> /etc/environment
fi
''',
        "# The sandbox never persists a broad GitHub token; Git uses the launch-scoped credential helper.\n",
    ),
    # ADR 0039 amendment (#642): check-t3 omits the Token line from gh auth status output.
    (
        'echo "=== GitHub Auth Status ===" && (gh auth status 2>&1 || true)\n',
        'echo "=== GitHub Auth Status ===" && (gh auth status 2>&1 | grep -v \'Token:\' || true)\n',
    ),
    # ADR 0231: the browser stage names the T3 Code browser and the Playwright image, not a local Playwright MCP.
    (
        'echo "   • MCP: Playwright & Chrome DevTools (headless, sandbox-free)"\n',
        'echo "   • T3 Code browser: preview_* tools; Playwright runs from its image (see Workstation Context)"\n',
    ),
    # ADR 0240: Gemini Helium replaces Hydrogen as the Antigravity pre-query seed default.
    ('"slug": "gemini-4-hydrogen",\n', '"slug": "gemini-helium",\n'),
    ('"name": "Gemini 4 Hydrogen",\n', '"name": "Gemini Helium",\n'),
    (
        '"aliases": [f"{instance_id}-default", "gemini-4-hydrogen-xhigh"],\n',
        '"aliases": [f"{instance_id}-default"],\n',
    ),
    # ADR 0241: prompts and scripts from the launch bundle are placed before the bundle variable is unset.
    ('    unset VAULT_ENV_BUNDLE_B64 2>/dev/null || true\n',
     '    # Prompts go into the agents\' instruction files and scripts onto PATH (ADR 0241); the repository\'s own AGENTS.md is untouched.\n'
     '    python3 "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/secrets_placement.py" 2>/dev/null || true\n'
     '    unset VAULT_ENV_BUNDLE_B64 2>/dev/null || true\n'),
    # Issue #1037: host Git defaults stay in global config and are never exported or persisted.
    HOST_GIT_IDENTITY_EXPORT,
    # ADR 0214 (2026-12-30): per-account 0600 auth.json + XDG_DATA_HOME replaces the global export.
    ('    if [ -n "${OPENCODE_GO_API_KEY:-}" ]; then\n'
     '        export OPENCODE_API_KEY="$OPENCODE_GO_API_KEY"\n'
     '    fi\n', ''),
    # ADR 0190 amendment (2026-12-30): launch environment persisted for SSH sessions from this launch only.
    (
        '\n# The sandbox never persists a broad GitHub token; Git uses the launch-scoped credential helper.\n',
        '\n' + SESSION_ENV_BLOCK + '\n# The sandbox never persists a broad GitHub token; Git uses the launch-scoped credential helper.\n',
    ),
]
CURRENT = OLD
for _before, _after in POST_SPLIT_DELTAS:
    assert CURRENT.count(_before) == 1, _before
    CURRENT = CURRENT.replace(_before, _after, 1)


def test_inlining_the_stage_files_reproduces_the_monolithic_script():
    assert inlined_startup_text() == CURRENT


def test_every_moved_block_is_verbatim_in_exactly_one_stage_file():
    for path in startup_stage_files():
        block = path.read_text(encoding="utf-8")
        assert block and CURRENT.count(block) == 1, path.name
        assert MAIN.count(block) == 0, f"{path.name} is also still in startup.sh"


def test_the_main_script_is_the_old_script_minus_the_blocks_plus_the_dispatch():
    remaining = CURRENT
    for path in startup_stage_files():
        remaining = remaining.replace(path.read_text(encoding="utf-8"), "", 1)
    lines = MAIN.splitlines(keepends=True)
    begin, end = lines.index(HEADER_BEGIN), lines.index(HEADER_END)
    without_header = [*lines[:begin], *lines[end + 2:]]
    without_dispatch = [line for line in without_header if not DISPATCH_LINE.fullmatch(line)]
    assert "".join(without_dispatch) == remaining


def test_the_main_script_runs_every_phase_once_in_declared_order():
    phases = [match["phase"] for line in MAIN.splitlines(keepends=True) if (match := DISPATCH_LINE.fullmatch(line))]
    assert phases == [phase.name for phase in STARTUP_PHASES]
    assert inline_stages(MAIN) == CURRENT


def test_the_registry_order_is_the_order_the_blocks_had_in_the_old_script():
    positions = [CURRENT.index(path.read_text(encoding="utf-8")) for path in startup_stage_files()]
    assert positions == sorted(positions)
    assert len(startup_stages()) == len(positions) == 12


def test_only_cross_cutting_enable_checks_stay_in_the_main_script():
    """Credentials setup and the Python requirements install read several options at once, so they stay in main."""
    without_session_env = MAIN.replace(SESSION_ENV_BLOCK, "")
    kept = [line.strip() for line in without_session_env.splitlines() if "ENABLE_" in line and not line.startswith("#")]
    assert kept == [
        'if [ "${ENABLE_MODAL:-}" = "1" ] || [ "${ENABLE_SOPS:-}" = "1" ] || [ "${ENABLE_T3:-}" = "1" ]; then',
        'if [ "${ENABLE_MODAL:-}" = "1" ]; then',
        'if [ "${ENABLE_T3:-}" = "1" ]; then',
        'if [ "${ENABLE_MODAL:-}" = "1" ]; then',
        'if [ "${ENABLE_T3_PERSISTENCE:-0}" = "1" ] && [ -x "/usr/local/bin/t3-usage-sync" ] && [ -d "/root/.t3-storage" ]; then',
    ]


def test_the_script_still_ends_by_replacing_itself_with_sleep_infinity():
    assert MAIN.rstrip("\n").splitlines()[-1] == "exec sleep infinity"
    assert "trap cleanup_t3 EXIT SIGTERM" in MAIN
