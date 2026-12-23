"""Multi-profile Modal Volume import and `t3 usage` verification helpers."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
from typing import Any, Callable, Sequence

import modal

from sandbox.profiles import get_client_for_profile, load_profiles_config
from shared import t3_usage_copy, t3_usage_layout, t3_usage_roots, t3_usage_slim

from ._store import OPENCODE_NAME_RE, SQLITE_NAME_RE, T3UsageStore
from ._verify import T3_BINARY, verify_combined_usage

DEFAULT_USAGE_VOLUME = "t3code-usage-v2"


def _copy_sqlite_consistent(src: Path, dst: Path, *, mtime_ns: int | None = None) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dst.name}.tmp-", dir=str(dst.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        src_conn = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
        try:
            dst_conn = sqlite3.connect(tmp_path)
            try:
                src_conn.backup(dst_conn)
            finally:
                dst_conn.close()
        finally:
            src_conn.close()
        target_mtime = mtime_ns if mtime_ns is not None else src.stat().st_mtime_ns
        os.utime(tmp_path, ns=(target_mtime, target_mtime))
        os.replace(tmp_path, dst)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _effective_mtime_ns(path: Path) -> int:
    latest = path.stat().st_mtime_ns
    for suffix in ("-wal", "-shm"):
        sidecar = path.with_name(f"{path.name}{suffix}")
        if sidecar.is_file():
            latest = max(latest, sidecar.stat().st_mtime_ns)
    return latest


def _open_volume(volume_name: str, *, profile: str | None = None) -> Any:
    client = get_client_for_profile(profile) if profile else None
    kwargs: dict[str, Any] = {"create_if_missing": False}
    if client is not None:
        kwargs["client"] = client
    return modal.Volume.from_name(volume_name, **kwargs)


def export_modal_usage_volume(
    volume_name: str,
    dest_dir: Path | str,
    *,
    profile: str | None = None,
    volume_opener: Callable[..., Any] = _open_volume,
) -> dict[str, Any]:
    """Downloads regular files from one Modal Volume (read-only) while preserving `mtime`."""
    volume = volume_opener(volume_name, profile=profile)
    root = Path(dest_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    files_written = 0
    bytes_written = 0
    for entry in volume.listdir("/", recursive=True):
        entry_type = getattr(getattr(entry, "type", None), "name", None) or str(
            getattr(entry, "type", "")
        )
        if "DIRECTORY" in entry_type.upper():
            continue
        rel = str(getattr(entry, "path", "")).lstrip("/")
        if not rel or ".." in Path(rel).parts:
            continue
        target = (root / rel).resolve()
        if target != root and root not in target.parents:
            raise ValueError(f"Unsafe volume entry path: {rel!r}")
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = b"".join(volume.read_file(entry.path))
        target.write_bytes(payload)
        mtime = getattr(entry, "mtime", None)
        if isinstance(mtime, (int, float)) and mtime > 0:
            os.utime(target, (float(mtime), float(mtime)))
        files_written += 1
        bytes_written += len(payload)
    return {
        "volume": volume_name,
        "profile": profile,
        "dest_dir": str(root),
        "files_written": files_written,
        "bytes_written": bytes_written,
    }


def _find_opencode_dbs(src: Path) -> list[Path]:
    candidates: list[Path] = []
    for sub in (src / "opencode", src / "data" / "opencode", src / ".local" / "share" / "opencode"):
        if not sub.is_dir():
            continue
        for item in sorted(sub.iterdir()):
            if item.is_file() and OPENCODE_NAME_RE.fullmatch(item.name):
                candidates.append(item)
    return candidates


def _find_conversation_dbs(src: Path) -> list[Path]:
    for sub in (
        src / "conversations",
        src / "antigravity" / "conversations",
        src / ".gemini" / "antigravity" / "conversations",
    ):
        if sub.is_dir():
            return sorted(
                p for p in sub.iterdir()
                if p.is_file() and not p.name.startswith(".") and SQLITE_NAME_RE.fullmatch(p.name)
            )
    return []


def _merge_rates(target_rates: Path, src_rates: Path) -> None:
    if not src_rates.is_file():
        return
    try:
        incoming = json.loads(src_rates.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    if not isinstance(incoming, dict):
        return
    if target_rates.is_file() and target_rates.stat().st_mtime_ns > src_rates.stat().st_mtime_ns:
        return
    t3_usage_layout._atomic_json(target_rates, incoming)


def _unique_opencode_dest(opencode_dir: Path, src_name: str, tag: str) -> Path:
    stem = Path(src_name).stem
    base = stem if stem.startswith("opencode") else f"opencode-{stem}"
    candidate = opencode_dir / f"{base}.db"
    if not candidate.exists():
        return candidate
    clean_tag = re.sub(r"[^A-Za-z0-9_-]+", "-", tag).strip("-") or "imported"
    suffix = "" if base == "opencode" else f"-{base.removeprefix('opencode-')}"
    idx = 0
    while True:
        counter = f"-{idx}" if idx else ""
        candidate = opencode_dir / f"opencode-{clean_tag}{suffix}{counter}.db"
        if not candidate.exists():
            return candidate
        idx += 1


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _maybe_convert_legacy_source(src: Path, work_dir: Path, idx: int) -> Path:
    if t3_usage_layout.active(src) or (src / "cache").is_dir():
        return src
    has_transcripts = any(
        (src / d).is_dir()
        for d in (".claude", ".claude-profile", ".codex", ".codex-profile")
    )
    if not has_transcripts or not T3_BINARY.is_file():
        return src
    try:
        from scripts.t3_usage_volume_migrate import build_volume_dir
    except ImportError:
        return src
    converted = work_dir / f"converted-{idx}"
    build_volume_dir(src, converted)
    return converted


def import_usage_dirs(
    sources: Sequence[Path | str | tuple[str, Path | str]],
    target_dir: Path | str,
    *,
    verify: bool = True,
) -> dict[str, Any]:
    """Merges one or more usage directories (v1 or records-1) into `target_dir` safely."""
    target = Path(target_dir)
    target_cache = target / "cache"
    target_conv = target / "conversations"
    target_oc = target / "opencode"
    (target_cache / "deltas").mkdir(parents=True, exist_ok=True)
    target_conv.mkdir(parents=True, exist_ok=True)
    target_oc.mkdir(parents=True, exist_ok=True)

    caches_to_merge: list[dict[str, Any]] = []
    max_version = 0

    existing_ver, _base, _data = t3_usage_layout._storage_version_and_base(target_cache)
    if existing_ver is not None:
        max_version = max(max_version, existing_ver)
    existing_merged = t3_usage_layout._merged_storage(target_cache)
    if isinstance(existing_merged, dict) and existing_merged.get("files") is not None:
        caches_to_merge.append(t3_usage_roots.canonicalize(existing_merged))

    existing_oc_hashes = {
        _sha256_file(p) for p in target_oc.iterdir() if p.is_file() and OPENCODE_NAME_RE.fullmatch(p.name)
    }
    conversations_imported = 0
    opencode_imported = 0
    labeled_sources: list[tuple[str, Path]] = []
    for idx, entry in enumerate(sources):
        if isinstance(entry, tuple):
            label, raw_path = entry
            labeled_sources.append((label, Path(raw_path)))
        else:
            p = Path(entry)
            labeled_sources.append((p.name or f"source-{idx}", p))

    with tempfile.TemporaryDirectory(prefix="t3-legacy-src-") as legacy_tmp:
        legacy_root = Path(legacy_tmp)
        normalized_sources: list[tuple[str, Path]] = []
        for idx, (label, raw_src) in enumerate(labeled_sources):
            converted = _maybe_convert_legacy_source(raw_src, legacy_root, idx)
            normalized_sources.append((label, converted))

        for _label, src in normalized_sources:
            src_cache = src / "cache"
            if src_cache.is_dir():
                src_ver, _b, _d = t3_usage_layout._storage_version_and_base(src_cache)
                if src_ver is not None:
                    max_version = max(max_version, src_ver)
                src_merged = t3_usage_layout._merged_storage(src_cache)
                if isinstance(src_merged, dict) and src_merged.get("files") is not None:
                    caches_to_merge.append(t3_usage_roots.canonicalize(src_merged))

        # Resolve the complete cache history before touching the target. A strict
        # conflict must leave the destination untouched rather than choose by order.
        canonical: dict[str, Any] | None = None
        version = max_version or 2
        if caches_to_merge:
            merged_cache = t3_usage_layout._merge(caches_to_merge, strict=True)
            version = merged_cache.get("version") or version
            merged_cache["version"] = version
            canonical = t3_usage_roots.canonicalize(merged_cache)

        for label, src in normalized_sources:
            src_cache = src / "cache"
            if src_cache.is_dir():
                _merge_rates(target_cache / "usage-model-rates.json", src_cache / "usage-model-rates.json")

            for db in _find_conversation_dbs(src):
                dest = target_conv / db.name
                src_mtime = _effective_mtime_ns(db)
                if dest.is_file() and _effective_mtime_ns(dest) >= src_mtime:
                    continue
                tmp_copy = target_conv / f".importing-{db.name}"
                try:
                    _copy_sqlite_consistent(db, tmp_copy, mtime_ns=src_mtime)
                    if t3_usage_slim.slim_antigravity_db(tmp_copy, dest):
                        os.utime(dest, ns=(src_mtime, src_mtime))
                        conversations_imported += 1
                finally:
                    tmp_copy.unlink(missing_ok=True)

            for oc in _find_opencode_dbs(src):
                with tempfile.TemporaryDirectory() as tmp:
                    snap = Path(tmp) / oc.name
                    src_mtime = _effective_mtime_ns(oc)
                    _copy_sqlite_consistent(oc, snap, mtime_ns=src_mtime)
                    digest = _sha256_file(snap)
                    if digest in existing_oc_hashes:
                        continue
                    dest = _unique_opencode_dest(target_oc, oc.name, label)
                    t3_usage_copy.redact_opencode_db(snap, dest, mtime_ns=src_mtime)
                    existing_oc_hashes.add(digest)
                    opencode_imported += 1

        # Remove folded deltas from target now that _merged_storage captured them cleanly.
        for delta in list((target_cache / "deltas").glob("*.json")):
            delta.unlink(missing_ok=True)

        merged_files_count = 0
        if canonical is not None:
            t3_usage_layout._atomic_json(target_cache / f"usage-scan-cache-v{version}.json", canonical)
            merged_files_count = len(canonical.get("files") or {})

        (target / t3_usage_layout.MARKER).write_text(
            f"{t3_usage_layout.LAYOUT_NAME}\n", encoding="utf-8"
        )

        result: dict[str, Any] = {
            "target_dir": str(target),
            "sources": [str(path) for _, path in labeled_sources],
            "cache_files": merged_files_count,
            "conversations_imported": conversations_imported,
            "opencode_imported": opencode_imported,
        }
        if verify:
            result["verification"] = verify_combined_usage(
                [path for _, path in normalized_sources], target
            )
        return result


def import_modal_volumes(
    sources: Sequence[tuple[str | None, str]],
    store: T3UsageStore,
    *,
    verify: bool = True,
    dry_run: bool = False,
    volume_opener: Callable[..., Any] = _open_volume,
) -> dict[str, Any]:
    """Exports read-only copies of Modal Volumes across profiles and imports them into `store`."""
    if not sources:
        raise ValueError("Specify at least one source volume.")
    with tempfile.TemporaryDirectory(prefix="t3-usage-import-") as tmp:
        tmp_root = Path(tmp)
        exports: list[dict[str, Any]] = []
        import_inputs: list[tuple[str, Path]] = []
        for idx, (profile, volume_name) in enumerate(sources):
            label = f"{profile or 'default'}-{volume_name}-{idx}"
            export_dir = tmp_root / f"src-{idx}"
            exports.append(
                export_modal_usage_volume(
                    volume_name,
                    export_dir,
                    profile=profile,
                    volume_opener=volume_opener,
                )
            )
            import_inputs.append((label, export_dir))

        target = tmp_root / "dry-run-target" if dry_run else store.root
        if not dry_run:
            with store._lock:
                summary = import_usage_dirs(import_inputs, target, verify=verify)
                store._hash_cache.clear()
        else:
            if store.root.is_dir():
                shutil.copytree(store.root, target, dirs_exist_ok=True)
            summary = import_usage_dirs(import_inputs, target, verify=verify)
        summary["exports"] = exports
        summary["dry_run"] = dry_run
        return summary


def resolve_profile_volume_specs(
    volumes: Sequence[str] | None,
    profiles: Sequence[str] | None,
    *,
    all_profiles: bool = False,
) -> list[tuple[str | None, str]]:
    """Builds `(profile, volume_name)` pairs from CLI flags."""
    raw_vols = list(volumes or [DEFAULT_USAGE_VOLUME])
    raw_profiles = list(profiles or [])
    if all_profiles:
        cfg = load_profiles_config()
        raw_profiles = list(cfg.keys()) or [None]  # type: ignore[list-item]

    pairs: list[tuple[str | None, str]] = []
    for vol in raw_vols:
        if ":" in vol:
            prof, name = vol.split(":", 1)
            pairs.append((prof.strip() or None, name.strip()))
        elif raw_profiles:
            for prof in raw_profiles:
                pairs.append((prof.strip() if prof else None, vol.strip()))
        else:
            pairs.append((None, vol.strip()))
    return pairs
