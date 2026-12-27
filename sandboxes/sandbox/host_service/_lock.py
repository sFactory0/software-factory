"""Committed Python dependency lock for Factory Host service installs (ADR 0248)."""

from __future__ import annotations

from pathlib import Path
import re
import tomllib

LOCK_FILENAME = "requirements-host.lock"
_PIN_RE = re.compile(
    r"^(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]+\])?==(?P<version>[A-Za-z0-9][A-Za-z0-9._+!-]*)(?:\s*;.*)?$"
)
_HASH_RE = re.compile(r"--hash=sha256:[0-9a-f]{64}")
_DIRECT_SPEC_RE = re.compile(r"^\s*(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)")


class HostLockError(RuntimeError):
    """The host dependency lock is missing, unpinned, or disagrees with pyproject."""


def normalize_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name.strip()).lower()


def _logical_lines(text: str) -> list[str]:
    lines: list[str] = []
    current = ""
    for raw in text.splitlines():
        line = raw.rstrip()
        if line.endswith("\\"):
            current += line[:-1].strip() + " "
            continue
        line = (current + line).strip()
        current = ""
        if not line or line.startswith("#"):
            continue
        lines.append(line)
    if current.strip():
        lines.append(current.strip())
    return lines


def parse_lock_text(text: str) -> dict[str, dict[str, object]]:
    """Parse a pip-compatible hash-verified lock into normalized package entries."""
    entries: dict[str, dict[str, object]] = {}
    for line in _logical_lines(text):
        if line.startswith("-"):
            raise HostLockError(f"Host lock options are not allowed on a requirement line: {line[:120]}")
        head = line.split(" --hash=", 1)[0].strip()
        match = _PIN_RE.fullmatch(head)
        if not match:
            raise HostLockError(f"Host lock requirement is not an exact == pin: {line[:120]}")
        hashes = _HASH_RE.findall(line)
        if not hashes:
            raise HostLockError(f"Host lock requirement has no sha256 hash: {head}")
        name = normalize_name(match.group("name"))
        if name in entries:
            raise HostLockError(f"Host lock repeats package {name}.")
        entries[name] = {
            "name": name,
            "raw_name": match.group("name"),
            "version": match.group("version"),
            "hashes": hashes,
        }
    if not entries:
        raise HostLockError("Host lock contains no pinned requirements.")
    return entries


def parse_lock_file(path: Path) -> dict[str, dict[str, object]]:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise HostLockError(f"Host lock cannot be read: {exc}") from None
    return parse_lock_text(text)


def validate_lock_file(path: Path) -> dict[str, dict[str, object]]:
    """Validate one lock file; every requirement must be an exact, hashed pin."""
    entries = parse_lock_file(path)
    for entry in entries.values():
        if not entry["hashes"]:
            raise HostLockError(f"Host lock package {entry['name']} has no sha256 hash.")
    return entries


def _pyproject_requirements(pyproject_path: Path) -> list[str]:
    try:
        with Path(pyproject_path).open("rb") as handle:
            project = tomllib.load(handle)["project"]
    except (OSError, KeyError, tomllib.TOMLDecodeError) as exc:
        raise HostLockError(f"pyproject.toml cannot be read: {exc}") from None
    requirements = list(project.get("dependencies") or [])
    requirements.extend((project.get("optional-dependencies") or {}).get("docs") or [])
    return [str(item) for item in requirements]


def lock_agreement_problem(lock_path: Path, pyproject_path: Path) -> str | None:
    """Return a message when the lock is missing a direct pyproject runtime or docs dependency."""
    try:
        entries = validate_lock_file(lock_path)
        requirements = _pyproject_requirements(pyproject_path)
    except HostLockError as exc:
        return str(exc)
    missing: list[str] = []
    for requirement in requirements:
        match = _DIRECT_SPEC_RE.match(requirement)
        if not match:
            return f"Unrecognized pyproject dependency {requirement!r}."
        name = normalize_name(match.group("name"))
        if name not in entries:
            missing.append(name)
    if missing:
        return "Host lock is missing pyproject dependencies: " + ", ".join(sorted(missing))
    return None


__all__ = [
    "LOCK_FILENAME",
    "HostLockError",
    "lock_agreement_problem",
    "normalize_name",
    "parse_lock_file",
    "parse_lock_text",
    "validate_lock_file",
]
