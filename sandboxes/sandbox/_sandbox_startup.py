"""Apply factory-owned agent defaults before fresh or snapshot services start."""

import json
from importlib.resources import files

from sandbox._t3_snapshot import snapshot_startup_args


CODEX_SYSTEM_CONFIG = "/etc/codex/config.toml"
CLAUDE_MANAGED_MEMORY = "/etc/claude-code/CLAUDE.md"

# Passed by the launcher, rather than baked into startup.sh, so historical
# snapshots receive current defaults too. No profile volume is modified, and a
# failed write exits before any service starts. argv: JSON {path: text}, command...
INSTALL_DEFAULTS = """
import json
import os
from pathlib import Path
import sys

for name, text in json.loads(sys.argv[1]).items():
    path = Path(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(text, encoding='utf-8')
    temporary.chmod(0o644)
    temporary.replace(path)
os.execvp(sys.argv[2], sys.argv[2:])
""".strip()


def sandbox_defaults() -> dict[str, str]:
    """System files that make native subagents and `delegate_task` use the cheap models."""
    shared = files("shared")
    return {
        CODEX_SYSTEM_CONFIG: shared.joinpath("codex-config.toml").read_text(encoding="utf-8"),
        CLAUDE_MANAGED_MEMORY: shared.joinpath("claude-managed-memory.md").read_text(encoding="utf-8"),
    }


def sandbox_startup_args(
    branch: str, startup_script: str, *, from_snapshot: bool = False,
) -> tuple[str, ...]:
    """Install system agent defaults, reset cloned identity, then start services."""
    command = (
        snapshot_startup_args(branch, startup_script)
        if from_snapshot else ("bash", startup_script, branch)
    )
    return ("python3", "-c", INSTALL_DEFAULTS, json.dumps(sandbox_defaults()), *command)
