"""Committed Python dependency lock for Factory Host service installs (ADR 0248)."""

from __future__ import annotations

from pathlib import Path
import re
import tomllib
from typing import NamedTuple

LOCK_FILENAME = "requirements-host.lock"
_PIN_RE = re.compile(
    r"^(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]+\])?==(?P<version>[A-Za-z0-9][A-Za-z0-9._+!-]*)(?:\s*;.*)?$"
)
_HASH_RE = re.compile(r"--hash=sha256:[0-9a-f]{64}")
_REQUIREMENT_RE = re.compile(
    r"^\s*(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^\]]+\])?\s*(?P<spec>[^;]*?)\s*$"
)
_SPEC_RE = re.compile(r"^(?P<op>~=|==|!=|<=|>=|<|>)\s*(?P<version>[A-Za-z0-9][A-Za-z0-9._+!-]*(?:\.\*)?)$")
_PRE_RANK = {"a": 0, "alpha": 0, "b": 1, "beta": 1, "c": 2, "rc": 2, "pre": 2, "preview": 2}
_VERSION_RE = re.compile(
    r"^(?:(?P<epoch>[0-9]+)!)?(?P<release>[0-9]+(?:\.[0-9]+)*)"
    r"(?:[-_.]?(?P<pre_l>alpha|beta|preview|pre|rc|a|b|c)[-_.]?(?P<pre_n>[0-9]+)?)?"
    r"(?:(?:-(?P<post_n1>[0-9]+))|(?:[-_.]?(?P<post_l>post|rev|r)[-_.]?(?P<post_n2>[0-9]+)?))?"
    r"(?P<dev>[-_.]?dev[-_.]?(?P<dev_n>[0-9]+)?)?"
    r"(?:\+(?P<local>[A-Za-z0-9]+(?:[-_.][A-Za-z0-9]+)*))?$",
    re.IGNORECASE,
)
_PREFIX_RE = re.compile(r"^(?:(?P<epoch>[0-9]+)!)?(?P<release>[0-9]+(?:\.[0-9]+)*)$")


class _Version(NamedTuple):
    epoch: int
    release: tuple[int, ...]
    pre: tuple[int, int] | None
    post: int | None
    dev: int | None
    local: tuple[tuple[int, str], ...] | None


class _Wildcard(NamedTuple):
    epoch: int
    release: tuple[int, ...]


_MIN_VERSION = _Version(0, (0,), None, None, 0, None)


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


def _parse_version(raw: str) -> _Version:
    clean = str(raw).strip()
    if clean[:1] in ("v", "V"):
        clean = clean[1:]
    match = _VERSION_RE.fullmatch(clean)
    if not match:
        raise HostLockError(f"Unverifiable version {raw!r}.")
    epoch = int(match.group("epoch") or 0)
    release = tuple(int(part) for part in match.group("release").split("."))
    pre_l = match.group("pre_l")
    pre = (_PRE_RANK[pre_l.lower()], int(match.group("pre_n") or 0)) if pre_l else None
    post_n1 = match.group("post_n1")
    post_l = match.group("post_l")
    if post_n1 is not None:
        post = int(post_n1)
    elif post_l is not None:
        post = int(match.group("post_n2") or 0)
    else:
        post = None
    dev_group = match.group("dev")
    dev = int(match.group("dev_n") or 0) if dev_group is not None else None
    local_group = match.group("local")
    local = None
    if local_group is not None:
        local = tuple(
            (int(part), "") if part.isdigit() else (-1, part.lower())
            for part in re.split(r"[-_.]", local_group)
        )
    return _Version(epoch, release, pre, post, dev, local)


def _parse_prefix(raw: str) -> _Wildcard:
    clean = str(raw).strip()
    if clean[:1] in ("v", "V"):
        clean = clean[1:]
    match = _PREFIX_RE.fullmatch(clean)
    if not match:
        raise HostLockError(f"Unverifiable version prefix {raw!r}.")
    return _Wildcard(
        int(match.group("epoch") or 0),
        tuple(int(part) for part in match.group("release").split(".")),
    )


def _trimmed_release(release: tuple[int, ...]) -> tuple[int, ...]:
    end = len(release)
    while end and release[end - 1] == 0:
        end -= 1
    return release[:end]


def _release_key(version: _Version) -> tuple[int, tuple[int, ...]]:
    return version.epoch, _trimmed_release(version.release)


def _base_key(version: _Version) -> tuple:
    if version.pre is None and version.post is None and version.dev is not None:
        pre_rank, pre_n = -1, 0
    elif version.pre is None:
        pre_rank, pre_n = 3, 0
    else:
        pre_rank, pre_n = version.pre
    post_rank = 0 if version.post is None else 1
    post_n = 0 if version.post is None else version.post
    dev_rank = 1 if version.dev is None else 0
    dev_n = 0 if version.dev is None else version.dev
    suffix = (pre_rank, pre_n, post_rank, post_n, dev_rank, dev_n)
    return version.epoch, _trimmed_release(version.release), suffix


def _compare_versions(left: _Version, right: _Version) -> int:
    left_key, right_key = _base_key(left), _base_key(right)
    return (left_key > right_key) - (left_key < right_key)


def _is_prerelease(version: _Version) -> bool:
    return version.pre is not None or version.dev is not None


def _prefix_matches(version: _Version, epoch: int, prefix: tuple[int, ...]) -> bool:
    if version.epoch != epoch:
        return False
    release = version.release + (0,) * max(0, len(prefix) - len(version.release))
    return release[: len(prefix)] == prefix


def _equal_versions(candidate: _Version, expected: _Version) -> bool:
    if _base_key(candidate) != _base_key(expected):
        return False
    if expected.local is not None:
        return candidate.local == expected.local
    return True


def _greater_than(candidate: _Version, expected: _Version) -> bool:
    if expected.dev is not None:
        lower = expected._replace(dev=expected.dev + 1, local=None)
        return _compare_versions(candidate, lower) >= 0
    if expected.post is not None:
        lower = expected._replace(post=expected.post + 1, dev=0, local=None)
        return _compare_versions(candidate, lower) >= 0
    if _compare_versions(candidate, expected) <= 0:
        return False
    return not (
        _release_key(candidate) == _release_key(expected) and candidate.pre == expected.pre
    )


def _less_than(candidate: _Version, expected: _Version) -> bool:
    bound = expected if _is_prerelease(expected) else expected._replace(dev=0, local=None)
    if _compare_versions(bound, _MIN_VERSION) <= 0:
        return False
    return _compare_versions(candidate, bound) < 0


def _parse_clauses(
    requirement: str, spec_text: str
) -> list[tuple[str, _Version | _Wildcard]]:
    clauses: list[tuple[str, _Version | _Wildcard]] = []
    for piece in spec_text.split(","):
        piece = piece.strip()
        if not piece:
            continue
        match = _SPEC_RE.fullmatch(piece)
        if not match:
            raise HostLockError(f"Unverifiable pyproject specifier in {requirement!r}: {piece!r}.")
        op, version = match.group("op"), match.group("version")
        if version.endswith(".*"):
            if op not in ("==", "!="):
                raise HostLockError(
                    f"Unverifiable pyproject specifier in {requirement!r}: {piece!r}."
                )
            try:
                parsed_prefix = _parse_prefix(version[:-2])
            except HostLockError:
                raise HostLockError(
                    f"Unverifiable pyproject specifier in {requirement!r}: {piece!r}."
                ) from None
            clauses.append((op, parsed_prefix))
            continue
        try:
            parsed = _parse_version(version)
        except HostLockError as exc:
            raise HostLockError(
                f"Unverifiable pyproject specifier in {requirement!r}: {piece!r}: {exc}"
            ) from None
        if parsed.local is not None and op not in ("==", "!="):
            raise HostLockError(
                f"Unverifiable pyproject specifier in {requirement!r}: {piece!r} "
                "(local versions require == or !=)."
            )
        if op == "~=" and len(parsed.release) < 2:
            raise HostLockError(
                f"Unverifiable pyproject specifier in {requirement!r}: {piece!r} "
                "(compatible release needs at least two release segments)."
            )
        clauses.append((op, parsed))
    return clauses


def _satisfies(version: _Version, clauses: list[tuple[str, _Version | _Wildcard]]) -> bool:
    for op, expected in clauses:
        if isinstance(expected, _Wildcard):
            matches = _prefix_matches(version, expected.epoch, expected.release)
            if (op == "==" and not matches) or (op == "!=" and matches):
                return False
            continue
        if op == "~=":
            if (
                _compare_versions(version, expected) < 0
                or not _prefix_matches(version, expected.epoch, expected.release[:-1])
            ):
                return False
        elif op == "==" or op == "!=":
            equal = _equal_versions(version, expected)
            if (op == "==" and not equal) or (op == "!=" and equal):
                return False
        elif op == ">=":
            if _compare_versions(version, expected) < 0:
                return False
        elif op == "<=":
            if _compare_versions(version, expected) > 0:
                return False
        elif op == ">":
            if not _greater_than(version, expected):
                return False
        elif op == "<":
            if not _less_than(version, expected):
                return False
        else:
            raise HostLockError(f"Unverifiable pyproject operator {op!r}.")
    return True


def _parse_requirement(requirement: str) -> tuple[str, list[tuple[str, _Version | _Wildcard]]]:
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
            if not _satisfies(_parse_version(version), clauses):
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
