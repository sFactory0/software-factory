"""Build, inspect, stage, and commit `records-1` T3 usage archives."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import io
import os
from pathlib import Path
import shutil
import tarfile
import tempfile
import time
from typing import Any

from sandbox.age_passphrase import NotDecryptable, decrypt, looks_encrypted
from shared import t3_usage_layout

from ._fs import (
    atomic_write_bytes,
    ensure_stage_dirs,
    normalize_rel_path,
    readable_files_under,
    validate_archive_member_path,
    validate_archive_payload,
)

RESTORE_PREFIX = ".t3-usage-restore-"
PREVIOUS_PREFIX = ".t3-usage-prev-"


@dataclass(frozen=True)
class StagedArchive:
    """A validated archive extracted into an isolated directory beside the live store."""

    path: Path
    summary: dict[str, Any]


def build_bundle_tar_gz(root: Path, paths: list[str] | None = None) -> bytes:
    """A deterministic tar.gz of every readable usage artifact under ``root``."""
    allowed = dict(readable_files_under(root))
    selected = list(allowed)
    if paths:
        requested = {"/".join(normalize_rel_path(item)) for item in paths}
        unknown = sorted(requested - set(allowed))
        if unknown:
            raise PermissionError(f"Requested paths are not allowed: {unknown}")
        selected = [rel for rel in selected if rel in requested]

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", compresslevel=1) as tar:
        for rel in selected:
            data = allowed[rel].read_bytes()
            st = allowed[rel].stat()
            info = tarfile.TarInfo(name=rel)
            info.size = len(data)
            info.mtime = int(st.st_mtime)
            info.mode = 0o644
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _read_archive_bytes(src: Path, passphrase: str | None) -> bytes:
    raw = src.read_bytes()
    if looks_encrypted(raw):
        if passphrase is None:
            raise NotDecryptable(
                "This T3 usage backup is encrypted; pass a passphrase."
            )
        return decrypt(raw, passphrase)
    if passphrase is not None:
        raise NotDecryptable("This T3 usage backup is not encrypted.")
    return raw


def stage_archive(
    state_root: Path, src: Path, passphrase: str | None = None
) -> StagedArchive:
    """Validate ``src`` completely before returning a staging directory that can replace the live store."""
    raw = _read_archive_bytes(src, passphrase)
    state_root.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=RESTORE_PREFIX, dir=str(state_root)))
    try:
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tar:
            for member in tar.getmembers():
                if member.isdir():
                    continue
                if not member.isreg() or member.issym() or member.islnk():
                    raise ValueError(f"Unsupported archive entry type: {member.name!r}")
                parts = normalize_rel_path(member.name)
                rel = "/".join(parts)
                validate_archive_member_path(parts)
                extracted = tar.extractfile(member)
                if extracted is None:
                    raise ValueError(f"Missing payload for archive member: {rel!r}")
                payload = validate_archive_payload(rel, parts, extracted.read())
                if payload is None:
                    continue
                atomic_write_bytes(
                    staging / Path(*parts),
                    payload,
                    mtime_ns=int(member.mtime * 1_000_000_000)
                    if member.mtime
                    else None,
                )
        ensure_stage_dirs(staging)
        return StagedArchive(path=staging, summary=archive_summary(staging))
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def archive_summary(staging: Path) -> dict[str, Any]:
    files = readable_files_under(staging)
    total_bytes = 0
    latest_ns = 0
    conversations = 0
    opencode = 0
    for rel, path in files:
        st = path.stat()
        total_bytes += st.st_size
        latest_ns = max(latest_ns, st.st_mtime_ns)
        if rel.startswith("conversations/"):
            conversations += 1
        elif rel.startswith("opencode/"):
            opencode += 1
    deltas, opencode_writers = t3_usage_layout.details(staging)
    latest = (
        datetime.fromtimestamp(latest_ns / 1_000_000_000, tz=timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
        if latest_ns
        else None
    )
    return {
        "layout": t3_usage_layout.LAYOUT_NAME,
        "file_count": len(files),
        "total_bytes": total_bytes,
        "deltas": deltas,
        "opencode_databases": opencode,
        "opencode_writers": opencode_writers,
        "conversation_databases": conversations,
        "latest_activity": latest,
    }


def commit_staged(state_root: Path, staging: Path) -> Path:
    """Replace ``state_root/t3-usage`` with a previously staged archive."""
    root = state_root / "t3-usage"
    resolved_root = state_root.resolve()
    resolved_staging = staging.resolve()
    if resolved_staging.parent != resolved_root or not resolved_staging.name.startswith(
        RESTORE_PREFIX
    ):
        raise ValueError(
            "Refusing to restore from a directory outside the usage staging area."
        )
    if not resolved_staging.is_dir():
        raise FileNotFoundError("The staged T3 usage restore no longer exists.")

    previous = state_root / f"{PREVIOUS_PREFIX}{os.getpid()}-{time.time_ns()}"
    try:
        if root.exists():
            os.replace(root, previous)
        os.replace(staging, root)
        shutil.rmtree(previous, ignore_errors=True)
        return root
    except Exception:
        if not root.exists() and previous.exists():
            os.replace(previous, root)
        raise


def discard_staged(staging: Path) -> None:
    if staging.name.startswith(RESTORE_PREFIX):
        shutil.rmtree(staging, ignore_errors=True)
