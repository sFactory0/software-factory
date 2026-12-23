"""Marker-gated conflict-free T3 Code usage cache and OpenCode persistence helpers."""
from __future__ import annotations

from collections.abc import Callable, Mapping
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
from typing import Any

try:
    from shared import t3_usage_copy, t3_usage_layout_strict, t3_usage_roots
except ImportError:  # Installed as a standalone script beside its helper.
    import t3_usage_copy
    import t3_usage_layout_strict
    import t3_usage_roots

MergeConflict = t3_usage_layout_strict.MergeConflict

MARKER = ".usage-layout"
LAYOUT_NAME = "records-1"


def active(storage: Path) -> bool:
    """Return True when the storage directory opts into the records-1 layout."""
    marker = storage / MARKER
    return marker.is_file() and marker.read_text(errors="replace").strip() == LAYOUT_NAME


def sandbox_name(env: Mapping[str, str] | None = None) -> str:
    """Return a T3 OpenCode-safe sandbox filename token derived from T3_USAGE_WRITER_ID, SANDBOX_NAME, or APP_NAME."""
    values = env if env is not None else os.environ
    explicit = (values.get("T3_USAGE_WRITER_ID") or "").strip()
    if explicit and re.sub(r"[^A-Za-z0-9_-]", "", explicit) == explicit:
        return explicit
    original = values.get("SANDBOX_NAME") or values.get("APP_NAME") or ""
    reduced = re.sub(r"[^A-Za-z0-9_-]", "", original)
    if not original or reduced != original:
        digest = hashlib.sha256(original.encode("utf-8")).hexdigest()[:8]
        reduced = f"{reduced or 'sandbox'}-{digest}"
    return reduced


def _version(path: Path) -> int:
    match = re.search(r"-v(\d+)", path.name)
    return int(match.group(1)) if match else -1


def _cache_files(folder: Path) -> list[Path]:
    return sorted(folder.glob("usage-scan-cache-v*.json"), key=_version) if folder.is_dir() else []


def _load(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _intern(table: list[str], index: dict[str, int], value: str) -> int:
    existing = index.get(value)
    if existing is not None:
        return existing
    pos = len(table)
    table.append(value)
    index[value] = pos
    return pos


def _map_entry_rows(
    entry: Any,
    src_models: list[Any],
    src_sessions: list[Any],
    on_model: Callable[[str], Any],
    on_session: Callable[[str], Any],
) -> tuple[Any, bool]:
    """Copy an entry and transform interned model/session indices in its record rows."""
    if not isinstance(entry, dict):
        return entry, False
    if not isinstance(entry.get("r"), list) and not isinstance(entry.get("t"), list):
        return dict(entry), False
    copied = dict(entry)
    for field in ("r", "t"):
        rows = copied.get(field)
        if not isinstance(rows, list):
            continue
        out_rows: list[Any] = []
        for row in rows:
            if not isinstance(row, list):
                out_rows.append(row)
                continue
            new_row = list(row)
            if len(new_row) >= 11:
                if _is_int(new_row[1]) and 0 <= new_row[1] < len(src_models):
                    new_row[1] = on_model(str(src_models[new_row[1]]))
                if _is_int(new_row[2]) and 0 <= new_row[2] < len(src_sessions):
                    new_row[2] = on_session(str(src_sessions[new_row[2]]))
                if len(new_row) > 11 and _is_int(new_row[11]) and 0 <= new_row[11] < len(src_models):
                    new_row[11] = on_model(str(src_models[new_row[11]]))
            out_rows.append(new_row)
        copied[field] = out_rows
    return copied, True


def _remap_entry(
    entry: Any,
    src_models: list[Any],
    src_sessions: list[Any],
    dst_models: list[str],
    dst_model_idx: dict[str, int],
    dst_sessions: list[str],
    dst_session_idx: dict[str, int],
) -> tuple[Any, bool]:
    return _map_entry_rows(
        entry,
        src_models,
        src_sessions,
        lambda value: _intern(dst_models, dst_model_idx, value),
        lambda value: _intern(dst_sessions, dst_session_idx, value),
    )


def _normalize_entry(entry: Any, models: list[Any], sessions: list[Any]) -> Any:
    """Resolve interned row indices to literal strings for stable cross-cache equality checks."""
    normalized, _ = _map_entry_rows(entry, models, sessions, lambda v: ("m", v), lambda v: ("s", v))
    return normalized


def _merge_sources(caches: list[dict[str, Any]]) -> Any:
    dict_sources: dict[str, Any] = {}
    list_sources: list[Any] = []
    saw_dict = False
    saw_nonempty_list = False
    for cache in caches:
        src = cache.get("sources")
        if isinstance(src, dict):
            saw_dict = True
            dict_sources.update(src)
        elif isinstance(src, list) and src:
            saw_nonempty_list = True
            for item in src:
                if item not in list_sources:
                    list_sources.append(item)
    if saw_dict or not saw_nonempty_list:
        return dict_sources
    return list_sources


def _row_count(entry: Any) -> int:
    """Usage rows an entry holds, so a fuller read of a transcript is not replaced by a thinner one."""
    if not isinstance(entry, dict):
        return 0
    return sum(len(entry[field]) for field in ("r", "t") if isinstance(entry.get(field), list))


def _merge(
    caches: list[dict[str, Any]], covered: Any = None, *, strict: bool = False
) -> dict[str, Any]:
    winners: dict[str, tuple[Any, list[Any], list[Any]]] = {}
    candidates: dict[str, list[tuple[Any, list[Any], list[Any]]]] = {}
    version: Any = None
    for cache in caches:
        src_models = cache.get("models") if isinstance(cache.get("models"), list) else []
        src_sessions = cache.get("sessions") if isinstance(cache.get("sessions"), list) else []
        files = cache.get("files")
        if isinstance(files, dict):
            for path, entry in files.items():
                candidate = (entry, src_models, src_sessions)
                previous = winners.get(path)
                if previous is None or _row_count(entry) >= _row_count(previous[0]):
                    winners[path] = candidate
                if strict:
                    candidates.setdefault(path, []).append(candidate)
        if "version" in cache:
            version = cache["version"]

    models: list[str] = []
    model_idx: dict[str, int] = {}
    sessions: list[str] = []
    session_idx: dict[str, int] = {}
    merged_files: dict[str, Any] = {}
    saw_rows = False

    for path, winner in winners.items():
        if strict:
            normalized = [
                _normalize_entry(entry, model_list, session_list)
                for entry, model_list, session_list in candidates[path]
            ]
            winner = candidates[path][t3_usage_layout_strict.resolve_candidate(path, normalized)]
        entry, src_models, src_sessions = winner
        remapped, has_rows = _remap_entry(
            entry, src_models, src_sessions, models, model_idx, sessions, session_idx
        )
        merged_files[path] = remapped
        saw_rows = saw_rows or has_rows

    if not saw_rows:
        for cache in caches:
            for item in cache.get("models") or []:
                _intern(models, model_idx, str(item))
            for item in cache.get("sessions") or []:
                _intern(sessions, session_idx, str(item))

    merged: dict[str, Any] = {
        "files": merged_files,
        "sources": _merge_sources(caches),
        "models": models,
        "sessions": sessions,
    }
    if version is not None:
        merged["version"] = version
    if covered is not None:
        merged["coveredSince"] = covered
    return merged


def _atomic_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f"{path.name}.tmp.{os.getpid()}")
    temp.write_text(json.dumps(value, separators=(",", ":"), sort_keys=True), encoding="utf-8")
    temp.replace(path)


def _atomic_copy_newer(src: Path, dst: Path) -> bool:
    if not src.is_file():
        return False
    if dst.is_file() and src.stat().st_mtime_ns <= dst.stat().st_mtime_ns:
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    temp = dst.with_name(f"{dst.name}.tmp.{os.getpid()}")
    shutil.copy2(src, temp)
    temp.replace(dst)
    return True


def _base(storage_cache: Path) -> Path | None:
    files = _cache_files(storage_cache)
    return files[-1] if files else None


def _storage_version_and_base(storage_cache: Path) -> tuple[int | None, Path | None, dict[str, Any]]:
    base = _base(storage_cache)
    if base is not None:
        base_data = _load(base)
        ver = base_data.get("version")
        if _is_int(ver):
            return ver, base, base_data
        parsed = _version(base)
        return (parsed if parsed >= 0 else None), base, base_data
    deltas_dir = storage_cache / "deltas"
    if not deltas_dir.is_dir():
        return None, None, {}
    versions = [v for p in deltas_dir.glob("*.json") if _is_int(v := _load(p).get("version"))]
    if not versions:
        return None, None, {}
    top_ver = max(versions)
    return top_ver, None, {"version": top_ver, "files": {}, "sources": {}, "models": [], "sessions": []}


def _merged_storage(storage_cache: Path, exclude_name: str | None = None) -> dict[str, Any]:
    version, _, base_data = _storage_version_and_base(storage_cache)
    if version is None:
        return {}
    deltas_dir = storage_cache / "deltas"
    deltas = (
        sorted(deltas_dir.glob("*.json"), key=lambda f: (f.stat().st_mtime_ns, f.name))
        if deltas_dir.is_dir()
        else []
    )
    inputs = [t3_usage_roots.canonicalize(base_data)]
    for delta in deltas:
        if exclude_name and delta.stem == exclude_name:
            continue
        data = _load(delta)
        if data.get("version") == version:
            inputs.append(t3_usage_roots.canonicalize(data))  # keys an older sandbox wrote under its volume path
    return _merge(inputs, base_data.get("coveredSince"))


def _roots() -> dict[str, str]:
    """Where this sandbox's T3 Code scans each Sign-in root, by canonical root."""
    return t3_usage_roots.scan_roots(os.environ)


def hydrate(syncer: Any, counts: dict[str, int]) -> None:
    """Hydrate merged scan cache, baseline, and model rates into the sandbox."""
    version, base, _ = _storage_version_and_base(syncer.storage_cache)
    if version is not None:
        name = sandbox_name()
        roots = _roots()
        merged = t3_usage_roots.localize(_merged_storage(syncer.storage_cache), roots)
        baseline = t3_usage_roots.localize(_merged_storage(syncer.storage_cache, exclude_name=name), roots)
        local = _cache_files(syncer.userdata_dir)
        newer_local = next((p for p in reversed(local) if _version(p) > version), None)
        if newer_local is not None:
            _atomic_json(syncer.userdata_dir / f".usage-baseline-v{version}.json", baseline)
        else:
            local_same = next((p for p in reversed(local) if _load(p).get("version") == version), None)
            if local_same is not None:
                local_data = _load(local_same)
                covered = local_data.get("coveredSince", merged.get("coveredSince"))
                merged = _merge([merged, local_data], covered)
            target_name = base.name if base is not None else f"usage-scan-cache-v{version}.json"
            _atomic_json(syncer.userdata_dir / target_name, merged)
            _atomic_json(syncer.userdata_dir / f".usage-baseline-v{version}.json", baseline)
            counts["caches"] += 1

    rates = syncer.storage_cache / "usage-model-rates.json"
    if _atomic_copy_newer(rates, syncer.userdata_dir / rates.name):
        counts["caches"] += 1


def _build_delta(data: dict[str, Any], baseline: dict[str, Any]) -> dict[str, Any]:
    ver = data.get("version")
    if not baseline or baseline.get("version") != ver:
        delta = {
            key: data[key]
            for key in ("version", "files", "sources", "models", "sessions")
            if key in data
        }
        return delta

    local_files = data.get("files") if isinstance(data.get("files"), dict) else {}
    old_files = baseline.get("files") if isinstance(baseline.get("files"), dict) else {}
    local_models = data.get("models") if isinstance(data.get("models"), list) else []
    local_sessions = data.get("sessions") if isinstance(data.get("sessions"), list) else []
    base_models = baseline.get("models") if isinstance(baseline.get("models"), list) else []
    base_sessions = baseline.get("sessions") if isinstance(baseline.get("sessions"), list) else []

    delta_models: list[str] = []
    delta_model_idx: dict[str, int] = {}
    delta_sessions: list[str] = []
    delta_session_idx: dict[str, int] = {}
    delta_files: dict[str, Any] = {}
    saw_rows = False

    for path, entry in local_files.items():
        if path in old_files and _normalize_entry(entry, local_models, local_sessions) == _normalize_entry(
            old_files[path], base_models, base_sessions
        ):
            continue
        remapped, has_rows = _remap_entry(
            entry,
            local_models,
            local_sessions,
            delta_models,
            delta_model_idx,
            delta_sessions,
            delta_session_idx,
        )
        delta_files[path] = remapped
        saw_rows = saw_rows or has_rows

    if not saw_rows:
        old_m = set(str(x) for x in base_models)
        old_s = set(str(x) for x in base_sessions)
        delta_models = [str(x) for x in local_models if str(x) not in old_m]
        delta_sessions = [str(x) for x in local_sessions if str(x) not in old_s]

    local_sources = data.get("sources")
    if isinstance(local_sources, dict):
        old_sources = baseline.get("sources") if isinstance(baseline.get("sources"), dict) else {}
        delta_sources: Any = {k: v for k, v in local_sources.items() if old_sources.get(k) != v}
    elif isinstance(local_sources, list):
        old_list = baseline.get("sources") if isinstance(baseline.get("sources"), list) else []
        delta_sources = [v for v in local_sources if v not in old_list]
    else:
        delta_sources = {}

    return {
        "version": ver,
        "files": delta_files,
        "sources": delta_sources,
        "models": delta_models,
        "sessions": delta_sessions,
    }


def sync_cache(syncer: Any, counts: dict[str, int], name: str | None = None) -> None:
    """Write this sandbox's scan-cache delta and newer model rates to shared storage."""
    sandbox = name or sandbox_name()
    local_files = _cache_files(syncer.userdata_dir)
    if local_files:
        data = _load(local_files[-1])
        ver = data.get("version")
        if ver is not None:
            baseline = _load(syncer.userdata_dir / f".usage-baseline-v{ver}.json")
            delta = t3_usage_roots.canonicalize(_build_delta(data, baseline), _roots())
            if (
                delta.get("files")
                or delta.get("sources")
                or delta.get("models")
                or delta.get("sessions")
            ):
                _atomic_json(syncer.storage_cache / "deltas" / f"{sandbox}.json", delta)
                counts["caches"] += 1

    local_rates = syncer.userdata_dir / "usage-model-rates.json"
    if _atomic_copy_newer(local_rates, syncer.storage_cache / local_rates.name):
        counts["caches"] += 1


def sync_opencode(syncer: Any, counts: dict[str, int], name: str | None = None) -> None:
    """Write the sandbox's OpenCode database to its per-sandbox storage file as a Usage Copy (ADR 0169)."""
    sandbox = name or sandbox_name()
    source = syncer.home_dir / ".local/share/opencode/opencode.db"
    if not source.is_file():
        return
    sig: list[list[Any]] = [["usage-copy", t3_usage_copy.FORMAT_VERSION]]
    for candidate in (
        source,
        source.with_name(f"{source.name}-wal"),
        source.with_name(f"{source.name}-shm"),
    ):
        if candidate.is_file():
            st = candidate.stat()
            sig.append([candidate.name, st.st_size, st.st_mtime_ns])
    state_path = syncer.userdata_dir / ".opencode-sync-state.json"
    state = _load(state_path)
    dest = syncer.storage_opencode / f"opencode-{sandbox}.db"
    if state.get(sandbox) == sig and dest.is_file():
        return
    t3_usage_copy.redact_opencode_db(source, dest)
    syncer.userdata_dir.mkdir(parents=True, exist_ok=True)
    state[sandbox] = sig
    _atomic_json(state_path, state)
    t3_usage_copy.record_clean(syncer.userdata_dir, f"opencode/{dest.name}", dest)
    counts["transcripts"] += 1


def sync(syncer: Any, counts: dict[str, int]) -> None:
    """Sync both scan-cache deltas and per-sandbox OpenCode database."""
    name = sandbox_name()
    sync_cache(syncer, counts, name=name)
    sync_opencode(syncer, counts, name=name)


def compact(storage_cache: Path) -> int:
    """Merge same-version deltas into the base scan cache and delete compacted deltas."""
    if not active(storage_cache.parent):
        return 0
    version, base, _ = _storage_version_and_base(storage_cache)
    if version is None:
        return 0
    merged = _merged_storage(storage_cache)
    target_base = base if base is not None else storage_cache / f"usage-scan-cache-v{version}.json"
    _atomic_json(target_base, merged)
    count = 0
    deltas_dir = storage_cache / "deltas"
    if deltas_dir.is_dir():
        for delta in deltas_dir.glob("*.json"):
            if _load(delta).get("version") == version:
                delta.unlink()
                count += 1
    return count


def details(storage: Path) -> tuple[int, int]:
    """Return counts of pending cache deltas and per-sandbox OpenCode DB files."""
    deltas_dir = storage / "cache/deltas"
    opencode_dir = storage / "opencode"
    deltas = list(deltas_dir.glob("*.json")) if deltas_dir.is_dir() else []
    opencode = list(opencode_dir.glob("opencode-*.db")) if opencode_dir.is_dir() else []
    return len(deltas), len(opencode)
