"""Antigravity Usage Copies, storage normalisation and retention pruning (ADR 0156 S3, ADR 0169)."""
from __future__ import annotations

import contextlib
import json
import logging
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import time
from typing import Any
from urllib.parse import quote

try:
    from shared import t3_usage_copy, t3_usage_layout
except ImportError:  # Installed in /usr/local/bin beside t3_usage_sync.py.
    import t3_usage_copy
    import t3_usage_layout

logger = logging.getLogger("t3-usage-sync")

USED_TABLES = t3_usage_copy.ANTIGRAVITY_TABLES
DEFAULT_RETENTION_DAYS = 92
SECONDS_PER_DAY = 86400
_SLIM_STATE_FILE = ".antigravity-slim-state.json"
_PRUNE_SUBDIRS = ("conversations", "opencode", "cache/deltas")

_DDL = {
    "gen_metadata": "CREATE TABLE gen_metadata(idx INTEGER, data BLOB)",
    "steps": "CREATE TABLE steps(idx INTEGER, metadata BLOB)",
    "trajectory_metadata_blob": "CREATE TABLE trajectory_metadata_blob(data BLOB)",
}
_SELECT = {
    "gen_metadata": "SELECT rowid, idx, data FROM gen_metadata ORDER BY rowid",
    "steps": "SELECT rowid, idx, metadata FROM steps ORDER BY rowid",
    "trajectory_metadata_blob": "SELECT rowid, data FROM trajectory_metadata_blob ORDER BY rowid",
}
_INSERT = {
    "gen_metadata": "INSERT INTO gen_metadata(rowid, idx, data) VALUES (?, ?, ?)",
    "steps": "INSERT INTO steps(rowid, idx, metadata) VALUES (?, ?, ?)",
    "trajectory_metadata_blob": "INSERT INTO trajectory_metadata_blob(rowid, data) VALUES (?, ?)",
}


def _file_sig(path: Path) -> tuple[int, int] | None:
    try:
        st = path.stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def _source_signature(src: Path) -> list[int] | None:
    main_sig = _file_sig(src)
    if main_sig is None:
        return None
    raw_wal = _file_sig(Path(f"{src}-wal"))
    # SQLite mode=ro on WAL DBs creates an empty 0-byte -wal file; ignore empty placeholders.
    wal_sig = raw_wal if raw_wal is not None and raw_wal[1] > 0 else (0, 0)
    return [main_sig[0], main_sig[1], wal_sig[0], wal_sig[1]]


def _extract_tables_ro(db_path: Path) -> list[tuple[str, list[tuple[Any, ...]]]]:
    """Read all required usage tables in one consistent read transaction."""
    uri = f"file:{quote(str(db_path.resolve()))}?mode=ro"
    with contextlib.closing(sqlite3.connect(uri, uri=True, timeout=1.0)) as src_con:
        src_con.execute("BEGIN")
        try:
            present = {
                row[0]
                for row in src_con.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            extracted: list[tuple[str, list[tuple[Any, ...]]]] = []
            for table in USED_TABLES:
                if table in present:
                    rows = src_con.execute(_SELECT[table]).fetchall()
                    extracted.append((table, rows))
            return extracted
        finally:
            try:
                src_con.rollback()
            except sqlite3.Error:
                pass


def _read_source_tables(src: Path) -> list[tuple[str, list[tuple[Any, ...]]]]:
    """Read source SQLite DB in one read transaction, copying to temp only if ro+WAL fails on RO dir."""
    try:
        return _extract_tables_ro(src)
    except sqlite3.OperationalError as exc:
        wal = Path(f"{src}-wal")
        msg = str(exc).lower()
        is_readonly = ("readonly" in msg or "unable to open" in msg) and not os.access(src.parent, os.W_OK)
        if not wal.is_file() or not is_readonly:
            raise
        with tempfile.TemporaryDirectory(prefix="t3-ro-db-") as tmp_dir:
            scratch = Path(tmp_dir) / src.name
            shutil.copy2(src, scratch)
            shutil.copy2(wal, Path(f"{scratch}-wal"))
            shm = Path(f"{src}-shm")
            if shm.is_file():
                shutil.copy2(shm, Path(f"{scratch}-shm"))
            return _extract_tables_ro(scratch)


def slim_antigravity_db(src: Path, dst: Path) -> bool:
    """Write the Usage Copy of an Antigravity database: its usage tables, keeping only usage fields and rowids."""
    try:
        st = src.stat()
        wal_sig = _file_sig(Path(f"{src}-wal"))
        mtime_ns = max(st.st_mtime_ns, wal_sig[0]) if wal_sig and wal_sig[1] > 0 else st.st_mtime_ns
        tables = [
            (table, t3_usage_copy.redact_antigravity_rows(table, rows))
            for table, rows in _read_source_tables(src)
        ]
    except (OSError, sqlite3.Error) as exc:
        logger.warning("Skipping unreadable Antigravity DB %s: %s", src, exc)
        return False

    if not tables:
        dst.unlink(missing_ok=True)
        return False

    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=dst.parent, prefix=f".{dst.name}.", suffix=".tmp")
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        with contextlib.closing(sqlite3.connect(tmp_path, timeout=1.0)) as dst_con:
            dst_con.execute("PRAGMA journal_mode=DELETE")
            for table, rows in tables:
                dst_con.execute(_DDL[table])
                if rows:
                    dst_con.executemany(_INSERT[table], rows)
            dst_con.commit()
        os.utime(tmp_path, ns=(st.st_atime_ns, mtime_ns))
        tmp_path.replace(dst)
        return True
    except (OSError, sqlite3.Error) as exc:
        logger.warning("Failed writing slim Antigravity DB %s: %s", dst, exc)
        return False
    finally:
        for suffix in ("", "-wal", "-shm"):
            Path(f"{tmp_name}{suffix}").unlink(missing_ok=True)


def _load_state(path: Path) -> dict[str, list[int]]:
    """Source signatures: [format version, main mtime, main size, WAL mtime, WAL size]."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {
                k: v for k, v in data.items()
                if isinstance(k, str) and isinstance(v, list) and len(v) == 5
            }
    except (OSError, ValueError):
        pass
    return {}


def sync_antigravity_slim(syncer: Any, counts: dict[str, int]) -> None:
    """Sync live Antigravity DBs as slim copies, detecting main/WAL changes via local state."""
    state_path = syncer.userdata_dir / _SLIM_STATE_FILE
    state = _load_state(state_path)
    dirty = False

    for live_dir in syncer.find_live_antigravity_conv_dirs():
        for db_file in sorted(live_dir.glob("*.db")):
            if not db_file.is_file():
                continue
            source_sig = _source_signature(db_file)
            if source_sig is None:
                continue
            sig = [t3_usage_copy.FORMAT_VERSION, *source_sig]
            target = syncer.storage_conversations / db_file.name
            if state.get(db_file.name) == sig and target.is_file():
                continue
            if slim_antigravity_db(db_file, target):
                state[db_file.name] = sig
                dirty = True
                counts["conversations"] += 1
                t3_usage_copy.record_clean(syncer.userdata_dir, f"conversations/{target.name}", target)

    if dirty:
        syncer.userdata_dir.mkdir(parents=True, exist_ok=True)
        t3_usage_layout._atomic_json(state_path, state)


def _rewrite_copy(kind: str, path: Path) -> bool:
    """Replace a stored copy with its Usage Copy form, keeping its modification time."""
    if kind == "opencode":
        try:
            t3_usage_copy.redact_opencode_db(path, path, mtime_ns=path.stat().st_mtime_ns)
        except sqlite3.Error as exc:
            logger.warning("Could not redact OpenCode copy %s: %s", path, exc)
            return False
        return True
    return slim_antigravity_db(path, path)


def normalize_storage(storage_dir: Path, userdata_dir: Path) -> int:
    """Rewrite every stored OpenCode and Antigravity copy that is not a Usage Copy; return how many changed.

    Copies from before this format, and copies pulled from the Factory Host that still hold conversation text,
    are rewritten here, so a sandbox never pushes or reuses content it must not keep. A copy a producer has
    recorded as clean is not re-checked. A copy that cannot be read is left alone and retried on the next sync;
    a readable copy that cannot be made usage-only is removed, since the live database and the Factory Host
    keep the source of truth.
    """
    state = t3_usage_copy.read_clean_state(userdata_dir)
    original = dict(state)
    rewritten = 0
    seen: set[str] = set()
    for kind, folder in (("conversation", "conversations"), ("opencode", "opencode")):
        directory = storage_dir / folder
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.db")):
            if not path.is_file() or path.name.startswith("."):
                continue
            rel = f"{folder}/{path.name}"
            seen.add(rel)
            sig = t3_usage_copy.clean_signature(path)
            if state.get(rel) == sig:
                continue
            problems = t3_usage_copy.copy_violations(kind, path)
            if problems:
                if any(p.startswith(t3_usage_copy.UNREADABLE) for p in problems):
                    logger.info("Stored T3 usage copy %s is unreadable for now; it is checked again next sync", rel)
                    state.pop(rel, None)
                    continue
                _rewrite_copy(kind, path)
                problems = t3_usage_copy.copy_violations(kind, path)
                if problems:
                    logger.warning("Removing stored T3 usage copy %s; it could not be made usage-only", rel)
                    path.unlink(missing_ok=True)
                    state.pop(rel, None)
                    continue
                rewritten += 1
                sig = t3_usage_copy.clean_signature(path)
            state[rel] = sig
    for stale in set(state) - seen:
        del state[stale]
    if state != original:
        t3_usage_copy.write_clean_state(userdata_dir, state)
    if rewritten:
        logger.info("Rewrote %d stored T3 usage copies to the usage-only format", rewritten)
    return rewritten


def retention_days(userdata_dir: Path) -> int | None:
    """Return configured T3 usageHistoryRetentionDays (default 92, or None for 'unlimited')."""
    settings_path = userdata_dir / "settings.json"
    try:
        raw = json.loads(settings_path.read_text(encoding="utf-8")).get("usageHistoryRetentionDays")
    except (OSError, ValueError, AttributeError):
        return DEFAULT_RETENTION_DAYS
    if raw == "unlimited":
        return None
    if isinstance(raw, int) and not isinstance(raw, bool) and raw > 0:
        return raw
    return DEFAULT_RETENTION_DAYS


def prune_storage(storage_dir: Path, userdata_dir: Path, *, now: float | None = None) -> int:
    """Remove expired usage artifacts from a marker volume according to retention settings."""
    if not t3_usage_layout.active(storage_dir):
        return 0
    days = retention_days(userdata_dir)
    if days is None:
        return 0
    cutoff = (time.time() if now is None else now) - (days * SECONDS_PER_DAY)
    removed = 0
    for rel_dir in _PRUNE_SUBDIRS:
        target_dir = storage_dir / rel_dir
        if not target_dir.is_dir():
            continue
        for entry in list(target_dir.iterdir()):
            try:
                st = entry.stat()
            except FileNotFoundError:
                continue
            if not entry.is_file():
                continue
            if st.st_mtime < cutoff:
                try:
                    entry.unlink(missing_ok=True)
                    removed += 1
                except (FileNotFoundError, IsADirectoryError):
                    continue
    return removed
