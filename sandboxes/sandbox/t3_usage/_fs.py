"""Allowed `records-1` paths, payload validation, and atomic writes for the T3 usage store."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile

from shared import t3_usage_copy, t3_usage_layout, t3_usage_slim

SCAN_CACHE_RE = re.compile(r"^usage-scan-cache-v\d+\.json$")
JSON_NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}\.json$")
SQLITE_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}\.db$")
OPENCODE_NAME_RE = re.compile(r"^opencode(?:-[A-Za-z0-9._-]+)?\.db$")
SQLITE_HEADER = b"SQLite format 3\x00"
MAX_JSON_BYTES = 64 * 1024 * 1024
MAX_SQLITE_BYTES = 256 * 1024 * 1024


class PayloadTooLargeError(ValueError):
    """Raised when an uploaded T3 usage artifact exceeds the store size cap."""


def normalize_rel_path(rel_path: str) -> tuple[str, ...]:
    raw = (rel_path or "").strip()
    if not raw or "\\" in raw or "\x00" in raw:
        raise ValueError(f"Invalid path: {rel_path!r}")
    parts = tuple(raw.lstrip("/").split("/"))
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError(f"Invalid path: {rel_path!r}")
    return parts


def validate_json_dict(data: bytes) -> None:
    if len(data) > MAX_JSON_BYTES:
        raise PayloadTooLargeError(f"JSON payload exceeds {MAX_JSON_BYTES} bytes")
    try:
        parsed = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid JSON payload: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValueError("JSON payload must be an object")


def validate_sqlite_bytes(
    data: bytes, *, allowed_tables: frozenset[str] | None = None
) -> None:
    if len(data) > MAX_SQLITE_BYTES:
        raise PayloadTooLargeError(f"SQLite payload exceeds {MAX_SQLITE_BYTES} bytes")
    if not data.startswith(SQLITE_HEADER):
        raise ValueError("Payload is not a valid SQLite database")
    with tempfile.NamedTemporaryFile(suffix=".db") as tmp:
        tmp.write(data)
        tmp.flush()
        try:
            conn = sqlite3.connect(f"file:{tmp.name}?mode=ro", uri=True)
            try:
                row = conn.execute("PRAGMA quick_check").fetchone()
                if not row or row[0] != "ok":
                    raise ValueError(f"SQLite integrity check failed: {row}")
                if allowed_tables is not None:
                    rows = conn.execute(
                        "SELECT name FROM sqlite_master WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%'"
                    ).fetchall()
                    found = {str(r[0]) for r in rows}
                    disallowed = found - allowed_tables
                    if disallowed:
                        raise PermissionError(
                            f"Conversation DB contains un-slimmed tables: {sorted(disallowed)}"
                        )
            finally:
                conn.close()
        except sqlite3.DatabaseError as exc:
            raise ValueError(f"Corrupt SQLite payload: {exc}") from exc


def atomic_write_bytes(
    dest: Path,
    data: bytes,
    *,
    mtime_ns: int | None = None,
    mode: int | None = None,
) -> int:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dest.name}.tmp-", dir=str(dest.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if mode is not None:
            os.chmod(tmp_path, mode)
        if mtime_ns is not None:
            os.utime(tmp_path, ns=(mtime_ns, mtime_ns))
        os.replace(tmp_path, dest)
        return dest.stat().st_mtime_ns
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def readable_files_under(root: Path) -> list[tuple[str, Path]]:
    items: list[tuple[str, Path]] = []
    marker = root / t3_usage_layout.MARKER
    if marker.is_file():
        items.append((t3_usage_layout.MARKER, marker))

    cache_dir = root / "cache"
    if cache_dir.is_dir():
        for path in sorted(cache_dir.iterdir()):
            if path.is_file() and (
                SCAN_CACHE_RE.fullmatch(path.name)
                or path.name == "usage-model-rates.json"
            ):
                items.append((f"cache/{path.name}", path))
        deltas_dir = cache_dir / "deltas"
        if deltas_dir.is_dir():
            for path in sorted(deltas_dir.iterdir()):
                if path.is_file() and JSON_NAME_RE.fullmatch(path.name):
                    items.append((f"cache/deltas/{path.name}", path))

    conv_dir = root / "conversations"
    if conv_dir.is_dir():
        for path in sorted(conv_dir.iterdir()):
            if (
                path.is_file()
                and not path.name.startswith(".")
                and SQLITE_NAME_RE.fullmatch(path.name)
                and path.stat().st_size > 0
            ):
                items.append((f"conversations/{path.name}", path))

    oc_dir = root / "opencode"
    if oc_dir.is_dir():
        for path in sorted(oc_dir.iterdir()):
            if (
                path.is_file()
                and OPENCODE_NAME_RE.fullmatch(path.name)
                and path.stat().st_size > 0
            ):
                items.append((f"opencode/{path.name}", path))

    return items


def ensure_stage_dirs(stage: Path) -> None:
    (stage / "cache" / "deltas").mkdir(parents=True, exist_ok=True)
    (stage / "conversations").mkdir(parents=True, exist_ok=True)
    (stage / "opencode").mkdir(parents=True, exist_ok=True)
    marker = stage / t3_usage_layout.MARKER
    marker.write_text(f"{t3_usage_layout.LAYOUT_NAME}\n", encoding="utf-8")


def validate_archive_member_path(parts: tuple[str, ...]) -> None:
    if not (
        parts == (t3_usage_layout.MARKER,)
        or (
            len(parts) == 2
            and parts[0] == "cache"
            and (
                SCAN_CACHE_RE.fullmatch(parts[1])
                or parts[1] == "usage-model-rates.json"
            )
        )
        or (
            len(parts) == 3
            and parts[:2] == ("cache", "deltas")
            and JSON_NAME_RE.fullmatch(parts[2])
        )
        or (
            len(parts) == 2
            and parts[0] == "conversations"
            and not parts[1].startswith(".")
            and SQLITE_NAME_RE.fullmatch(parts[1])
        )
        or (
            len(parts) == 2
            and parts[0] == "opencode"
            and OPENCODE_NAME_RE.fullmatch(parts[1])
        )
    ):
        raise ValueError(f"Unexpected path in usage backup: {'/'.join(parts)!r}")


def validate_archive_payload(
    rel_path: str, parts: tuple[str, ...], data: bytes
) -> bytes | None:
    """Validate one archive member and return the bytes to store, or None to omit it.

    Databases are redacted to their Usage Copy form, so an archive made before the usage-only format restores
    usage without conversation text (ADR 0169).
    """
    if rel_path.endswith(".json"):
        validate_json_dict(data)
        return data
    if rel_path.endswith(".db"):
        validate_sqlite_bytes(data)
        return _usage_copy_bytes(parts[0], data)
    return data


def _usage_copy_bytes(folder: str, data: bytes) -> bytes | None:
    try:
        if folder == "opencode":
            return t3_usage_copy.redact_opencode_bytes(data)
        with tempfile.TemporaryDirectory(prefix="t3-usage-redact-") as tmp:
            source = Path(tmp) / "source.db"
            source.write_bytes(data)
            target = Path(tmp) / "usage-copy.db"
            if not t3_usage_slim.slim_antigravity_db(source, target):
                return None
            return target.read_bytes()
    except sqlite3.Error as exc:
        raise ValueError(f"Corrupt SQLite payload: {exc}") from exc
