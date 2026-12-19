"""Identify the shared instruction bundle a sandbox is running, before an agent follows its steps.

The bundle under `sandboxes/shared/skills/` declares one instruction contract in `contract.json`. A bundle that
predates the contract is reported as undeclared but remains usable; one that declares a contract this CLI does not
support is incompatible and names the refresh action. No secret is read.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

CONTRACT_FILE = "contract.json"
SUPPORTED_CONTRACTS = (1,)
DEFAULT_REFRESH = (
    "Relaunch the sandbox from the current Factory image, or use the skills in the current "
    "software-factory checkout."
)
_CANDIDATES = (
    Path("/root/.agents/skills"),
    Path(__file__).resolve().parents[2] / "shared" / "skills",
    Path("/opt/sandboxes/shared/skills"),
)


@dataclass(frozen=True)
class InstructionStatus:
    """What instruction contract is installed and whether this CLI can follow it."""

    state: str  # compatible | undeclared | incompatible | unreadable
    revision: int | None
    supported: tuple[int, ...]
    source: str
    message: str

    @property
    def usable(self) -> bool:
        return self.state != "incompatible"


def _candidate_dirs() -> tuple[Path, ...]:
    explicit = os.environ.get("FACTORY_SKILLS_DIR", "").strip()
    return (Path(explicit).expanduser(), *_CANDIDATES) if explicit else _CANDIDATES


def _latest_supported() -> int:
    return max(SUPPORTED_CONTRACTS)


def _is_file(path: Path) -> bool:
    try:
        return path.is_file()
    except OSError:
        return False


def read_instruction_status(skills_dir: Path | None = None) -> InstructionStatus:
    """Read the installed bundle's contract, or explain why it cannot be judged."""
    candidates = (skills_dir,) if skills_dir is not None else _candidate_dirs()
    for candidate in candidates:
        path = candidate / CONTRACT_FILE
        if not _is_file(path):
            continue
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            revision = raw["contract"]
            refresh = str(raw.get("refresh") or DEFAULT_REFRESH)
            if type(revision) is not int:
                raise TypeError("contract must be an integer")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return InstructionStatus(
                "unreadable", None, SUPPORTED_CONTRACTS, str(path),
                f"The instruction contract at {path} could not be read ({type(exc).__name__}). {DEFAULT_REFRESH}",
            )
        supported = ", ".join(str(item) for item in SUPPORTED_CONTRACTS)
        if revision in SUPPORTED_CONTRACTS:
            return InstructionStatus(
                "compatible", revision, SUPPORTED_CONTRACTS, str(path),
                f"Instructions declare contract {revision}, which this CLI supports ({supported}).",
            )
        return InstructionStatus(
            "incompatible", revision, SUPPORTED_CONTRACTS, str(path),
            f"Instructions declare contract {revision}, which this CLI does not support ({supported}). {refresh}",
        )
    source = str(skills_dir) if skills_dir is not None else "no shared skill bundle was found"
    return InstructionStatus(
        "undeclared", None, SUPPORTED_CONTRACTS, source,
        f"No instruction contract was found at {source}. These instructions may predate contract "
        f"{_latest_supported()}; they remain usable unless they conflict with the project status report. "
        f"{DEFAULT_REFRESH}",
    )


def instruction_notice(status: InstructionStatus | None = None) -> str | None:
    """A one-line warning for commands that may run under incompatible instructions, or None."""
    status = status or read_instruction_status()
    if status.state in ("incompatible", "unreadable"):
        return f"Instruction contract: {status.message}"
    return None


__all__ = ["InstructionStatus", "SUPPORTED_CONTRACTS", "instruction_notice", "read_instruction_status"]
