"""Apply factory-owned agent defaults before fresh or snapshot services start."""

from importlib.resources import files

from sandbox._t3_snapshot import snapshot_startup_args


CODEX_SYSTEM_CONFIG = "/etc/codex/config.toml"

# Passed by the launcher, rather than baked into startup.sh, so historical
# snapshots receive current defaults too. No profile volume is modified.
CONFIGURE_CODEX = """
import os
from pathlib import Path
import sys

path = Path(sys.argv[1])
path.parent.mkdir(parents=True, exist_ok=True)
temporary = path.with_suffix('.toml.tmp')
temporary.write_text(sys.argv[2], encoding='utf-8')
temporary.chmod(0o644)
temporary.replace(path)
os.execvp(sys.argv[3], sys.argv[3:])
""".strip()


def sandbox_startup_args(
    branch: str, startup_script: str, *, from_snapshot: bool = False,
) -> tuple[str, ...]:
    """Install system Codex defaults, reset cloned identity, then start services."""
    command = (
        snapshot_startup_args(branch, startup_script)
        if from_snapshot else ("bash", startup_script, branch)
    )
    config = files("shared").joinpath("codex-config.toml").read_text(encoding="utf-8")
    return ("python3", "-c", CONFIGURE_CODEX, CODEX_SYSTEM_CONFIG, config, *command)
