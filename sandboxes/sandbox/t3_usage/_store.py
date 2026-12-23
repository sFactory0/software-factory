"""Authoritative Factory Host store for ADR 0156 `records-1` T3 Code usage history."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import threading
import time
from typing import Any

from sandbox.age_passphrase import check_passphrase, encrypt
from shared import t3_usage_copy, t3_usage_layout, t3_usage_slim

from . import _archive
from ._archive import StagedArchive
from ._fs import (
    JSON_NAME_RE,
    OPENCODE_NAME_RE,
    SCAN_CACHE_RE,
    SQLITE_NAME_RE,
    PayloadTooLargeError,
    atomic_write_bytes,
    normalize_rel_path,
    readable_files_under,
    validate_json_dict,
    validate_sqlite_bytes,
)
from ._tokens import validate_writer_id

_LOCKS_GUARD = threading.Lock()
_ROOT_LOCKS: dict[Path, threading.RLock] = {}
_RESTORE_HOLDS: dict[Path, object | None] = {}


class UsageStoreBusy(RuntimeError):
    """A restore preview is open, so writer uploads must retry rather than race the replacement."""


def _lock_for(path: Path) -> threading.RLock:
    resolved = path.resolve()
    with _LOCKS_GUARD:
        lock = _ROOT_LOCKS.get(resolved)
        if lock is None:
            lock = threading.RLock()
            _ROOT_LOCKS[resolved] = lock
        return lock


class T3UsageStore:
    """Thread-safe host storage for `records-1` T3 usage artifacts under `<state_root>/t3-usage`."""

    def __init__(self, state_root: Path | str) -> None:
        self.state_root = Path(state_root)
        self.root = self.state_root / "t3-usage"
        self._lock = _lock_for(self.root)
        self._hash_cache: dict[str, tuple[int, int, str]] = {}

    def ensure_initialized(self) -> Path:
        with self._lock:
            self.root.mkdir(parents=True, exist_ok=True)
            (self.root / "cache" / "deltas").mkdir(parents=True, exist_ok=True)
            (self.root / "conversations").mkdir(parents=True, exist_ok=True)
            (self.root / "opencode").mkdir(parents=True, exist_ok=True)
            marker = self.root / t3_usage_layout.MARKER
            desired = f"{t3_usage_layout.LAYOUT_NAME}\n"
            if (
                not marker.is_file()
                or marker.read_text(encoding="utf-8", errors="ignore").strip()
                != t3_usage_layout.LAYOUT_NAME
            ):
                atomic_write_bytes(marker, desired.encode("utf-8"))
            return self.root

    def _sha256_for(self, rel_path: str, path: Path, st: os.stat_result) -> str:
        cached = self._hash_cache.get(rel_path)
        if cached and cached[0] == st.st_size and cached[1] == st.st_mtime_ns:
            return cached[2]
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        self._hash_cache[rel_path] = (st.st_size, st.st_mtime_ns, digest)
        return digest

    def manifest(self) -> dict[str, Any]:
        with self._lock:
            self.ensure_initialized()
            files: list[dict[str, Any]] = []
            total_bytes = 0
            for rel_path, path in readable_files_under(self.root):
                st = path.stat()
                total_bytes += st.st_size
                files.append(
                    {
                        "path": rel_path,
                        "size": st.st_size,
                        "mtime_ns": st.st_mtime_ns,
                        "sha256": self._sha256_for(rel_path, path, st),
                    }
                )
            return {
                "layout": t3_usage_layout.LAYOUT_NAME,
                "total_bytes": total_bytes,
                "file_count": len(files),
                "files": files,
            }

    def read_rel_path(self, rel_path: str) -> tuple[bytes, str, int]:
        parts = normalize_rel_path(rel_path)
        normalized = "/".join(parts)
        with self._lock:
            allowed = dict(readable_files_under(self.root))
            if normalized not in allowed:
                if any(part.startswith("..") for part in parts):
                    raise PermissionError("Path traversal rejected")
                target = self.root / Path(*parts)
                if not target.exists():
                    raise FileNotFoundError(normalized)
                raise PermissionError(
                    f"Path is not readable via usage API: {normalized}"
                )
            path = allowed[normalized]
            st = path.stat()
            data = path.read_bytes()
            sha = self._sha256_for(normalized, path, st)
            return data, sha, st.st_mtime_ns

    def build_bundle_tar_gz(self, paths: list[str] | None = None) -> bytes:
        with self._lock:
            self.ensure_initialized()
            return _archive.build_bundle_tar_gz(self.root, paths)

    def _classify_write(
        self, writer_id: str, parts: tuple[str, ...]
    ) -> tuple[str, Path]:
        if parts == ("cache", "deltas", f"{writer_id}.json"):
            return "delta", self.root / "cache" / "deltas" / f"{writer_id}.json"
        if parts == ("cache", "usage-model-rates.json"):
            return "rates", self.root / "cache" / "usage-model-rates.json"
        if parts == ("opencode", f"opencode-{writer_id}.db"):
            return "opencode", self.root / "opencode" / f"opencode-{writer_id}.db"
        if (
            len(parts) == 2
            and parts[0] == "conversations"
            and not parts[1].startswith(".")
            and SQLITE_NAME_RE.fullmatch(parts[1])
        ):
            return "conversation", self.root / "conversations" / parts[1]
        raise PermissionError(
            f"Writer {writer_id!r} may not write path {'/'.join(parts)!r}"
        )

    def put_writer_file(
        self,
        writer_id: str,
        rel_path: str,
        data: bytes,
        *,
        mtime_ns: int | None = None,
        sha256: str | None = None,
    ) -> dict[str, Any]:
        clean_writer = validate_writer_id(writer_id)
        parts = normalize_rel_path(rel_path)
        normalized = "/".join(parts)
        kind, dest = self._classify_write(clean_writer, parts)

        actual_sha = hashlib.sha256(data).hexdigest()
        if sha256 is not None and sha256.strip().lower() != actual_sha:
            raise ValueError("X-Sha256 digest mismatch")

        if kind in ("delta", "rates"):
            validate_json_dict(data)
        elif kind == "opencode":
            validate_sqlite_bytes(data)
            t3_usage_copy.require_usage_copy("opencode", data)
        else:
            validate_sqlite_bytes(
                data, allowed_tables=frozenset(t3_usage_slim.USED_TABLES)
            )
            t3_usage_copy.require_usage_copy("conversation", data)

        with self._lock:
            if _RESTORE_HOLDS.get(self.root.resolve()) is not None:
                raise UsageStoreBusy("T3 usage restore is in progress; retry later.")
            self.ensure_initialized()
            if dest.is_file():
                existing_st = dest.stat()
                existing_sha = self._sha256_for(normalized, dest, existing_st)
                if existing_sha == actual_sha:
                    return {
                        "path": normalized,
                        "sha256": actual_sha,
                        "size": existing_st.st_size,
                        "mtime_ns": existing_st.st_mtime_ns,
                        "updated": False,
                    }
                if (
                    kind in ("conversation", "rates")
                    and mtime_ns is not None
                    and mtime_ns < existing_st.st_mtime_ns
                ):
                    return {
                        "path": normalized,
                        "sha256": existing_sha,
                        "size": existing_st.st_size,
                        "mtime_ns": existing_st.st_mtime_ns,
                        "updated": False,
                        "reason": "stale-mtime",
                    }
            stored_mtime_ns = atomic_write_bytes(dest, data, mtime_ns=mtime_ns)
            self._hash_cache[normalized] = (len(data), stored_mtime_ns, actual_sha)
            return {
                "path": normalized,
                "sha256": actual_sha,
                "size": len(data),
                "mtime_ns": stored_mtime_ns,
                "updated": True,
            }

    def compact(self) -> dict[str, Any]:
        with self._lock:
            self.ensure_initialized()
            compacted = t3_usage_layout.compact(self.root / "cache")
            self._hash_cache.clear()
            version, _base, _ = t3_usage_layout._storage_version_and_base(
                self.root / "cache"
            )
            return {
                "layout": t3_usage_layout.LAYOUT_NAME,
                "version": version,
                "compacted_deltas": compacted,
            }

    def prune(self, days: int = 92) -> dict[str, Any]:
        if days < 1:
            raise ValueError("days must be >= 1")
        with self._lock:
            self.ensure_initialized()
            cutoff = time.time() - (days * 86400)
            removed = 0
            prune_dirs = getattr(
                t3_usage_slim,
                "_PRUNE_SUBDIRS",
                ("conversations", "opencode", "cache/deltas"),
            )
            for rel_dir in prune_dirs:
                target_dir = self.root / rel_dir
                if not target_dir.is_dir():
                    continue
                for entry in list(target_dir.iterdir()):
                    if entry.is_file() and entry.stat().st_mtime < cutoff:
                        entry.unlink(missing_ok=True)
                        removed += 1
            self._hash_cache.clear()
            return {"removed": removed, "days": days}

    def status(self) -> dict[str, Any]:
        with self._lock:
            self.ensure_initialized()
            deltas, opencode_writers = t3_usage_layout.details(self.root)
            manifest = self.manifest()
            return {
                "root": str(self.root),
                "layout": t3_usage_layout.LAYOUT_NAME,
                "active": t3_usage_layout.active(self.root),
                "files": manifest["file_count"],
                "total_bytes": manifest["total_bytes"],
                "deltas": deltas,
                "opencode_writers": opencode_writers,
            }

    def backup_archive(
        self, dest_path: Path | str, passphrase: str | None = None
    ) -> Path:
        dest = Path(dest_path)
        if passphrase is not None:
            check_passphrase(passphrase)
        with self._lock:
            if not self.root.is_dir():
                raise FileNotFoundError(
                    f"T3 usage directory does not exist: {self.root}"
                )
            payload = _archive.build_bundle_tar_gz(self.root)
        if passphrase is not None:
            payload = encrypt(payload, passphrase)
        atomic_write_bytes(dest, payload, mode=0o600)
        return dest

    def stage_archive(
        self, src_path: Path | str, passphrase: str | None = None
    ) -> StagedArchive:
        """Validate an archive and extract it into a staging directory without touching live usage."""
        if passphrase is not None:
            check_passphrase(passphrase)
        return _archive.stage_archive(self.state_root, Path(src_path), passphrase)

    def begin_restore(self) -> object:
        """Pause writer uploads and return the hold token that confirms or cancels them."""
        root = self.root.resolve()
        with self._lock:
            if _RESTORE_HOLDS.get(root) is not None:
                raise UsageStoreBusy("A T3 usage restore is already in progress.")
            token = object()
            _RESTORE_HOLDS[root] = token
            return token

    def end_restore(self, token: object) -> None:
        root = self.root.resolve()
        with self._lock:
            if _RESTORE_HOLDS.get(root) is token:
                _RESTORE_HOLDS.pop(root, None)

    def commit_staged(self, staged: StagedArchive, hold_token: object) -> Path:
        root = self.root.resolve()
        with self._lock:
            if _RESTORE_HOLDS.get(root) is not hold_token:
                raise ValueError("The T3 usage restore hold is no longer active.")
            self.state_root.mkdir(parents=True, exist_ok=True)
            restored = _archive.commit_staged(self.state_root, staged.path)
            self._hash_cache.clear()
            _RESTORE_HOLDS.pop(root, None)
            return restored

    def discard_staged(self, staged: StagedArchive) -> None:
        _archive.discard_staged(staged.path)

    def restore_archive(
        self, src_path: Path | str, passphrase: str | None = None
    ) -> Path:
        staged = self.stage_archive(src_path, passphrase)
        try:
            hold = self.begin_restore()
        except Exception:
            self.discard_staged(staged)
            raise
        try:
            return self.commit_staged(staged, hold)
        except Exception:
            self.end_restore(hold)
            self.discard_staged(staged)
            raise

    def inspect_archive(
        self, src_path: Path | str, passphrase: str | None = None
    ) -> dict[str, Any]:
        """Validate and summarize an archive without pausing writers or replacing live usage."""
        staged = self.stage_archive(src_path, passphrase)
        try:
            return staged.summary
        finally:
            self.discard_staged(staged)
