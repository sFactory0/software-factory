"""Shared Agent Skill bundle shapes, public defaults, and API views."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sandbox.skills._errors import SkillsUnavailableError
from sandbox.skills._validate import validate_skills_bundle

SKILLS_ROOT = "skills"
SKILLS_PREFIX = "skills/"


@dataclass(frozen=True)
class SkillsSnapshot:
    repository: str
    branch: str
    head_sha: str
    files: dict[str, bytes]
    seeded: bool = False


@dataclass(frozen=True)
class SkillChange:
    path: str
    content: bytes | None = None


@dataclass(frozen=True)
class CommitResult:
    snapshot: SkillsSnapshot
    tree_sha: str
    changed: tuple[str, ...] = field(default_factory=tuple)


def public_defaults_dir() -> Path:
    """The public seed tree packaged with the backend, never baked into the environment image."""
    import shared

    return Path(shared.__file__).resolve().parent / "skills"


def load_public_defaults(root: Path | None = None) -> dict[str, bytes]:
    """Every file under the public `sandboxes/shared/skills/` blueprint, keyed under `skills/`."""
    directory = root or public_defaults_dir()
    if not directory.is_dir():
        raise SkillsUnavailableError(
            f"Public Shared Agent Skills defaults are missing at '{directory}'."
        )
    files: dict[str, bytes] = {}
    for path in sorted(directory.rglob("*")):
        relative = path.relative_to(directory)
        if not path.is_file() or "__pycache__" in relative.parts or relative.name == ".DS_Store":
            continue
        files[relative.as_posix()] = path.read_bytes()
    if not files:
        raise SkillsUnavailableError(
            f"Public Shared Agent Skills defaults are empty at '{directory}'."
        )
    return files


def repo_path(relative: str) -> str:
    return f"{SKILLS_PREFIX}{relative}"


def relative_path(path: str) -> str:
    if not isinstance(path, str) or not path.startswith(SKILLS_PREFIX):
        raise ValueError(f"Skill file must live under '{SKILLS_PREFIX}': {path!r}")
    relative = path[len(SKILLS_PREFIX):]
    if (
        not relative
        or relative.startswith("/")
        or "\\" in relative
        or "\0" in relative
        or any(part in ("", ".", "..") for part in relative.split("/"))
    ):
        raise ValueError(f"Invalid skill file path: {path!r}")
    return relative


def skill_name_from_path(path: str) -> str:
    relative = relative_path(path)
    if "/" not in relative:
        raise ValueError(f"Skill file must be inside a skill directory: {path!r}")
    return relative.split("/", 1)[0]


def apply_changes(files: Mapping[str, bytes], changes: list[SkillChange]) -> dict[str, bytes]:
    result = dict(files)
    for change in changes:
        relative = relative_path(change.path)
        if change.content is None:
            result.pop(relative, None)
        else:
            result[relative] = change.content
    return result


def _file_view(path: str, content: bytes) -> dict[str, Any]:
    try:
        text: str | None = content.decode("utf-8")
        binary = False
    except UnicodeDecodeError:
        text = None
        binary = True
    return {
        "path": path,
        "name": path[len(SKILLS_PREFIX):].split("/", 1)[1],
        "content": text,
        "binary": binary,
        "size": len(content),
    }


def snapshot_view(snapshot: SkillsSnapshot) -> dict[str, Any]:
    """The Dashboard view: skills with text content and validation state from one repo snapshot."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for relative in sorted(snapshot.files):
        if "/" not in relative:
            continue
        skill = relative.split("/", 1)[0]
        grouped.setdefault(skill, []).append(_file_view(repo_path(relative), snapshot.files[relative]))
    return {
        "repository": snapshot.repository,
        "path": SKILLS_PREFIX,
        "branch": snapshot.branch,
        "head_sha": snapshot.head_sha,
        "seeded": snapshot.seeded,
        "validation_errors": validate_skills_bundle(snapshot.files),
        "skills": [
            {"name": name, "files": grouped[name]}
            for name in sorted(grouped)
        ],
    }
