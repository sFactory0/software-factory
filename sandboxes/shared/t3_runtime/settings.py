"""Supply missing T3 delegation settings immediately before t3 serve starts."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile

DEFAULTS = {
    "delegationDefaultModelSelection": {
        "instanceId": "codex",
        "model": "gpt-6-luna",
        "options": [{"id": "reasoningEffort", "value": "xhigh"}],
    },
    "delegationFallbackModelSelection": {
        "instanceId": "claudeAgent",
        "model": "claude-haiku-5-5",
        "options": [],
    },
}


def apply_defaults(base: Path) -> bool:
    """Keep existing selections, explicit nulls, credentials and all unrelated settings."""
    path = base / "userdata" / "settings.json"
    settings = json.loads(path.read_text()) if path.exists() else {}
    if not isinstance(settings, dict):
        raise ValueError(f"Expected an object in {path}")
    missing = {key: value for key, value in DEFAULTS.items() if key not in settings}
    if not missing:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o600
    fd, temporary = tempfile.mkstemp(prefix=".factory-settings-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as target:
            json.dump({**settings, **missing}, target, indent=2)
            target.write("\n")
            target.flush()
            os.fsync(target.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return True


def main(argv: list[str]) -> None:
    binary, *arguments = argv
    if arguments and arguments[0] == "serve":
        base = Path(os.environ.get("T3CODE_HOME") or Path.home() / ".t3")
        for index, argument in enumerate(arguments):
            if argument == "--base-dir":
                base = Path(arguments[index + 1])
            elif argument.startswith("--base-dir="):
                base = Path(argument.split("=", 1)[1])
        apply_defaults(base.expanduser().resolve())
    os.execv(binary, [binary, *arguments])


if __name__ == "__main__":
    main(sys.argv[1:])
