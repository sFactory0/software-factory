"""Places a repository's prompts and scripts into a sandbox at launch (ADR 0241).

A prompt goes into a managed block in each agent's instruction file, the same way the Workstation Context
is written, so the repository's own AGENTS.md is never touched. A script becomes an executable on the
sandbox's PATH in ~/.scripts. Names are checked before anything is written, and a script never shadows a
command the image already provides. Nothing here prints a value; the report lists names only.

Run from startup.sh with the launch bundle in VAULT_ENV_BUNDLE_B64, as Python 3.
"""

from __future__ import annotations

import base64
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
import re

PROMPT_BEGIN = "<!-- BEGIN secrets-prompts -->"
PROMPT_END = "<!-- END secrets-prompts -->"
_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")
# The agent instruction files the Workstation Context already reaches (openshell-startup.sh).
INSTRUCTION_FILES = (".claude/CLAUDE.md", ".codex/AGENTS.md", ".config/opencode/AGENTS.md")
SCRIPTS_DIR = ".scripts"
PATH_LINE = 'export PATH="{scripts}:$PATH"'


@dataclass
class Placement:
    prompts: list[str] = field(default_factory=list)
    instruction_files: list[str] = field(default_factory=list)
    scripts: list[str] = field(default_factory=list)
    refused: list[str] = field(default_factory=list)


def _valid(name: str) -> bool:
    return bool(_NAME.fullmatch(name)) and name not in {".", ".."}


def prompt_block(prompts: dict[str, str]) -> str:
    """The managed block: each prompt under its name, in name order."""
    body = "\n\n".join(f"### {name}\n\n{prompts[name].rstrip()}" for name in sorted(prompts))
    return f"{PROMPT_BEGIN}\n## Repository prompts\n\n{body}\n{PROMPT_END}\n"


def _replace_block(existing: str, block: str | None) -> str:
    start = existing.find(PROMPT_BEGIN)
    end = existing.find(PROMPT_END)
    if start >= 0 and end > start:
        existing = existing[:start] + existing[end + len(PROMPT_END) :].lstrip("\n")
    if block is None:
        return existing.rstrip() + "\n" if existing.strip() else ""
    return (existing.rstrip() + "\n\n" + block) if existing.strip() else block


def place_prompts(prompts: dict[str, str], home: Path, placement: Placement) -> None:
    """Writes the managed block into each instruction file; an empty prompt set removes the block."""
    valid: dict[str, str] = {}
    for name, text in prompts.items():
        if not _valid(name) or PROMPT_BEGIN in text or PROMPT_END in text:
            placement.refused.append(f"prompt {name}")
            continue
        valid[name] = text
    block = prompt_block(valid) if valid else None
    for relative in INSTRUCTION_FILES:
        target = home / relative
        existing = target.read_text(encoding="utf-8") if target.is_file() else ""
        updated = _replace_block(existing, block)
        if updated == existing and not target.is_file():
            continue
        if updated != existing or not target.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(updated, encoding="utf-8")
            os.chmod(target, 0o600)
        placement.instruction_files.append(relative)
    placement.prompts.extend(sorted(valid))


def place_scripts(scripts: dict[str, str], home: Path, reserved: set[str], placement: Placement) -> None:
    directory = home / SCRIPTS_DIR
    for name in sorted(scripts):
        if not _valid(name) or name in reserved:
            placement.refused.append(f"script {name}")
            continue
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / name
        target.write_text(scripts[name], encoding="utf-8")
        os.chmod(target, 0o755)
        placement.scripts.append(name)


def ensure_path(home: Path) -> bool:
    """Adds the scripts directory to ~/.bashrc once. Returns True when a line was added."""
    bashrc = home / ".bashrc"
    line = PATH_LINE.format(scripts=str(home / SCRIPTS_DIR))
    existing = bashrc.read_text(encoding="utf-8") if bashrc.is_file() else ""
    if line in existing.splitlines():
        return False
    bashrc.write_text(existing + ("" if existing.endswith("\n") or not existing else "\n") + line + "\n", encoding="utf-8")
    return True


def place(bundle: dict, home: Path, reserved: set[str]) -> Placement:
    placement = Placement()
    place_prompts(dict(bundle.get("prompts") or {}), home, placement)
    place_scripts(dict(bundle.get("scripts") or {}), home, reserved, placement)
    if placement.scripts:
        ensure_path(home)
    return placement


def _reserved_commands() -> set[str]:
    """Commands the image already provides; a script with one of these names is refused, never linked over it."""
    bin_dir = Path("/usr/local/bin")
    return {entry.name for entry in bin_dir.iterdir()} if bin_dir.is_dir() else set()


def main() -> int:
    encoded = os.environ.get("VAULT_ENV_BUNDLE_B64", "")
    if not encoded:
        return 0
    try:
        bundle = json.loads(base64.b64decode(encoded).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        print("Warning: prompts and scripts were not placed; the launch bundle is unreadable.")
        return 0
    placement = place(bundle, Path(os.path.expanduser("~")), _reserved_commands())
    print(
        "Placed prompts "
        + (", ".join(placement.prompts) or "none")
        + "; scripts "
        + (", ".join(placement.scripts) or "none")
        + ("; refused " + ", ".join(placement.refused) if placement.refused else "")
        + "."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
