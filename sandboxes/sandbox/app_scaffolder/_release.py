"""App Template release identity and tree verification."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import subprocess
import tarfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

VERSION_FILE = "VERSION"
ATTESTATION_FILE = ".factory-release.json"
_SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
_IGNORED_DIRS = {".git", "node_modules", ".next", "_skills_source", "__pycache__"}


@dataclass(frozen=True)
class TemplateRelease:
    version: str
    tag: str
    source_commit: str
    tree_sha256: str

    def as_dict(self) -> dict[str, str]:
        return asdict(self)


def _files(root: Path, *, exclude_attestation: bool = True) -> dict[str, tuple[int, bytes]]:
    files: dict[str, tuple[int, bytes]] = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)
        if any(part in _IGNORED_DIRS for part in relative.parts):
            continue
        if exclude_attestation and relative.as_posix() == ATTESTATION_FILE:
            continue
        if path.is_symlink():
            files[relative.as_posix()] = (0o120000, os.readlink(path).encode("utf-8"))
        elif path.is_file():
            mode = 0o100755 if path.stat().st_mode & 0o111 else 0o100644
            files[relative.as_posix()] = (mode, path.read_bytes())
    return files


def tree_digest(files: dict[str, tuple[int, bytes]]) -> str:
    digest = hashlib.sha256()
    for name, (mode, content) in sorted(files.items()):
        digest.update(name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(f"{mode:o}".encode("ascii"))
        digest.update(b"\0")
        digest.update(hashlib.sha256(content).digest())
    return digest.hexdigest()


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    command = ["git", "-C", str(cwd), *args]
    try:
        return subprocess.run(command, capture_output=True, text=True, check=False)
    except OSError as exc:
        return subprocess.CompletedProcess(command, 127, "", str(exc))


def _tagged_files(template_dir: Path, tag: str) -> tuple[str, dict[str, tuple[int, bytes]]] | None:
    root_res = _git(template_dir, "rev-parse", "--show-toplevel")
    if root_res.returncode:
        return None
    root = Path(root_res.stdout.strip())
    try:
        relative_dir = template_dir.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return None
    commit = _git(root, "rev-parse", f"{tag}^{{commit}}")
    if commit.returncode:
        return None
    archive = subprocess.run(
        ["git", "-C", str(root), "archive", "--format=tar", tag, "--", relative_dir],
        capture_output=True,
        check=False,
    )
    if archive.returncode:
        return None
    prefix = relative_dir.rstrip("/") + "/"
    files: dict[str, tuple[int, bytes]] = {}
    try:
        with tarfile.open(fileobj=io.BytesIO(archive.stdout), mode="r:") as bundle:
            for member in bundle.getmembers():
                if not member.isfile() and not member.issym():
                    continue
                name = member.name.removeprefix(prefix)
                if not name or name == ATTESTATION_FILE:
                    continue
                stream = bundle.extractfile(member)
                content = stream.read() if stream else b""
                mode = 0o120000 if member.issym() else (0o100755 if member.mode & 0o111 else 0o100644)
                if member.issym():
                    content = member.linkname.encode("utf-8")
                files[name] = (mode, content)
    except tarfile.TarError:
        return None
    return commit.stdout.strip(), files


def inspect_template_release(
    template_dir: Path,
    *,
    allow_staged_attestation: bool = False,
) -> tuple[TemplateRelease | None, str | None]:
    """Returns an attested release only when source bytes match its immutable Git tag."""
    version_path = template_dir / VERSION_FILE
    try:
        version = version_path.read_text(encoding="utf-8").strip()
    except OSError:
        return None, "App Template has no VERSION file."
    if not _SEMVER.fullmatch(version):
        return None, f"App Template VERSION '{version}' is not major.minor.patch."
    tag = f"app-template/v{version}"

    attestation_path = template_dir / ATTESTATION_FILE
    if allow_staged_attestation and attestation_path.is_file():
        try:
            attestation: dict[str, Any] = json.loads(attestation_path.read_text(encoding="utf-8"))
            release = TemplateRelease(
                version=str(attestation["version"]), tag=str(attestation["tag"]),
                source_commit=str(attestation["source_commit"]), tree_sha256=str(attestation["tree_sha256"]),
            )
        except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
            return None, f"Staged App Template release attestation is invalid: {exc}"
        if release.version != version or release.tag != tag:
            return None, "Staged App Template release identity does not match VERSION."
        if not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", release.source_commit):
            return None, "Staged App Template source commit is invalid."
        if not re.fullmatch(r"[0-9a-f]{64}", release.tree_sha256):
            return None, "Staged App Template tree digest is invalid."
        if tree_digest(_files(template_dir)) != release.tree_sha256:
            return None, "App Template files changed after the published release was staged."
        return release, None

    tagged = _tagged_files(template_dir, tag)
    if tagged is None:
        return None, f"Published release tag '{tag}' could not be verified for this template directory."
    commit, expected = tagged
    actual = _files(template_dir)
    if actual != expected:
        return None, f"App Template content differs from immutable release tag '{tag}'."
    return TemplateRelease(version, tag, commit, tree_digest(expected)), None


def create_staging_attestation(template_dir: Path) -> dict[str, str] | None:
    """Creates image provenance only for a clean worktree exactly matching a release tag."""
    release, _ = inspect_template_release(template_dir)
    return release.as_dict() if release else None
