"""Host-side launch injection of Shared Agent Skills, with no config-repo credential in the sandbox."""

from __future__ import annotations

import base64
from typing import Any

from sandbox.skills._bundle import SkillsSnapshot


def launch_files(snapshot: SkillsSnapshot) -> dict[str, bytes]:
    """Every skill file relative to the sandbox home, for OpenShell and Docker staging."""
    return {
        f".agents/skills/{relative}": content
        for relative, content in sorted(snapshot.files.items())
    }


def modal_startup_files(snapshot: SkillsSnapshot, home: str = "/root") -> dict[str, Any]:
    """The INSTALL_DEFAULTS payload that writes the bundle before Modal startup services run."""
    files: dict[str, Any] = {}
    for relative, content in sorted(snapshot.files.items()):
        path = f"{home}/.agents/skills/{relative}"
        try:
            files[path] = content.decode("utf-8")
        except UnicodeDecodeError:
            files[path] = {
                "base64": base64.b64encode(content).decode("ascii"),
                "mode": 0o644,
            }
    return files
