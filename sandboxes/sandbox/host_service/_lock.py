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
_REQUIREMENT_RE = re.compile(
    r"^\s*(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^\]]+\])?\s*(?P<spec>[^;]*?)\s*$"
)
_SPEC_RE = re.compile(r"^(?P<op>~=|==|!=|<=|>=|<|>)\s*(?P<version>[A-Za-z0-9][A-Za-z0-9._+!-]*(?:\.\*)?)$")
_VERSION_RE = re.compile(
    r"^(?:v)?(?:(?P<epoch>\d+)!)?(?P<release>\d+(?:\.\d+)*)"
    r"(?:(?:[-_.]?(?P<pre_l>a|alpha|b|beta|c|rc|pre|preview)[-_.]?(?P<pre_n>\d*)))"
    r"?(?:(?:[-_.]?(?P<post_l>post|rev|r)[-_.]?(?P<post_n>\d*)))?"
    r"(?:(?:[-_.]?(?P<dev_l>dev)[-_.]?(?P<dev_n>\d*)))?"
    r"(?:\+[A-Za-z0-9.-]+)?$",
    re.IGNORECASE,
)
_PRE_RANK = {"a": 0, "alpha": 0, "b": 1, "beta": 1, "c": 2, "rc": 2, "pre": 2, "preview": 2}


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
    if not pyproject_path.is_file():
        raise HostLockError(f"pyproject.toml is missing: {pyproject_path}")
    try:
        with pyproject_path.open("rb") as handle:
            project = tomllib.load(handle)["project"]
    except (OSError, KeyError, tomllib.TOMLDecodeError) as exc:
        raise HostLockError(f"pyproject.toml cannot be read: {exc}") from None
    requirements = list(project.get("dependencies") or [])
    requirements.extend((project.get("optional-dependencies") or {}).get("docs") or [])
    return [str(item) for item in requirements]


def _version_key(raw: str) -> tuple:
    clean = str(raw).strip()
    if clean.startswith(("v", "V")):
        clean = clean[1:]
    match = _VERSION_RE.fullmatch(clean)
    if not match:
        raise HostLockError(f"Unverifiable version '{raw}'.")
    epoch = int(match.group("epoch") or 0)
    release = tuple(int(part) for part in match.group("release").split("."))
    pre_l = match.group("pre_l")
    post_l = match.group("post_l")
    dev_l = match.group("dev_l")
    pre_n = int(match.group("pre_n") or 0)
    post_n = int(match.group("post_n") or 0)
    dev_n = int(match.group("dev_n") or 0)
    if pre_l:
        stage = (1, _PRE_RANK[pre_l.lower()], pre_n, 1 if dev_l else 0, dev_n)
    elif post_l:
        stage = (3, post_n, 0, 1, 0)
    elif dev_l:
        stage = (0, 0, dev_n, 1, 0)
    else:
        stage = (2, 0, 0, 1, 0)
    return (epoch, release, stage)


def _compare_versions(left: str, right: str) -> int:
    left_epoch, left_release, left_stage = _version_key(left)
    right_epoch, right_release, right_stage = _version_key(right)
    size = max(len(left_release), len(right_release))
    left_padded = left_release + (0,) * (size - len(left_release))
    right_padded = right_release + (0,) * (size - len(right_release))
    left_key = (left_epoch, left_padded, left_stage)
    right_key = (right_epoch, right_padded, right_stage)
    return (left_key > right_key) - (left_key < right_key)


def _parse_clauses(requirement: str, spec_text: str) -> list[tuple[str, str]]:
    clauses: list[tuple[str, str]] = []
    for piece in spec_text.split(","):
        piece = piece.strip()
        if not piece:
            continue
        match = _SPEC_RE.fullmatch(piece)
        if not match:
            raise HostLockError(f"Unverifiable pyproject specifier in {requirement!r}: {piece!r}.")
        op, version = match.group("op"), match.group("version")
        if version.endswith(".*") and op not in ("==", "!="):
            raise HostLockError(f"Unverifiable pyproject specifier in {requirement!r}: {piece!r}.")
        if not version.endswith(".*"):
            _version_key(version)
        else:
            _version_key(version[:-2])
        clauses.append((op, version))
    return clauses


def _release_prefix_matches(version: str, prefix_raw: str) -> bool:
    prefix = _version_key(prefix_raw)[1]
    release = _version_key(version)[1]
    padded = release + (0,) * max(0, len(prefix) - len(release))
    return padded[: len(prefix)] == prefix


def _satisfies(version: str, clauses: list[tuple[str, str]]) -> bool:
    for op, expected in clauses:
        if op == "~=":
            prefix = _version_key(expected)[1]
            if len(prefix) < 2:
                raise HostLockError(f"Unverifiable compatible release specifier '~={expected}'.")
            if _compare_versions(version, expected) < 0 or not _release_prefix_matches(version, ".".join(map(str, prefix[:-1]))):
                return False
            continue
        if expected.endswith(".*"):
            matches = _release_prefix_matches(version, expected[:-2])
            if (op == "==" and not matches) or (op == "!=" and matches):
                return False
            continue
        comparison = _compare_versions(version, expected)
        if op == "==" and comparison != 0:
            return False
        if op == "!=" and comparison == 0:
            return False
        if op == ">=" and comparison < 0:
            return False
        if op == "<=" and comparison > 0:
            return False
        if op == ">" and comparison <= 0:
            return False
        if op == "<" and comparison >= 0:
            return False
    return True


def _parse_requirement(requirement: str) -> tuple[str, list[tuple[str, str]]]:
    match = _REQUIREMENT_RE.fullmatch(requirement)
    if not match:
        raise HostLockError(f"Unrecognized pyproject dependency {requirement!r}.")
    name = normalize_name(match.group("name"))
    return name, _parse_clauses(requirement, match.group("spec"))


def lock_agreement_problem(lock_path: Path, pyproject_path: Path) -> str | None:
    """Return why the lock disagrees with pyproject, or None when every requirement is satisfied."""
    try:
        entries = validate_lock_file(lock_path)
        requirements = _pyproject_requirements(pyproject_path)
    except HostLockError as exc:
        return str(exc)
    missing: list[str] = []
    for requirement in requirements:
        try:
            name, clauses = _parse_requirement(requirement)
            if name not in entries:
                missing.append(name)
                continue
            version = str(entries[name]["version"])
            if not _satisfies(version, clauses):
                return (
                    f"Host lock pins {name}=={version}, which does not satisfy "
                    f"pyproject requirement {requirement!r}."
                )
        except HostLockError as exc:
            return str(exc)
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
