"""Migrate and verify T3 Code usage persistent storage volumes (ADR 0156 S3)."""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
from typing import Any
from urllib.parse import quote

_SANDBOXES_DIR = Path(__file__).resolve().parents[1]
if str(_SANDBOXES_DIR) not in sys.path:
    sys.path.insert(0, str(_SANDBOXES_DIR))

from scripts import t3_usage_harness
from shared import t3_usage_layout, t3_usage_slim
from shared.image import DEFAULT_T3_USAGE_VOLUME, _volumes


class UsageVerificationError(AssertionError):
    """Raised when verify finds usage total differences between full and built directories."""


def _copy_consistent_sqlite(src: Path, dst: Path) -> bool:
    """Copy a SQLite database in WAL or DELETE mode into a standalone DELETE-mode copy."""
    if not src.is_file():
        return False
    st = src.stat()
    mtime_ns = _effective_mtime_ns(src)
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=dst.parent, prefix=f".{dst.name}.", suffix=".tmp")
    os.close(fd)
    tmp_path = Path(tmp_name)

    def _backup_from(db_path: Path) -> None:
        uri = f"file:{quote(str(db_path.resolve()))}?mode=ro"
        with (
            contextlib.closing(sqlite3.connect(uri, uri=True, timeout=1.0)) as src_con,
            contextlib.closing(sqlite3.connect(tmp_path, timeout=1.0)) as dst_con,
        ):
            src_con.backup(dst_con)
            dst_con.execute("PRAGMA journal_mode=DELETE")
            dst_con.commit()

    try:
        try:
            _backup_from(src)
        except sqlite3.OperationalError as exc:
            wal = Path(f"{src}-wal")
            msg = str(exc).lower()
            is_readonly = ("readonly" in msg or "unable to open" in msg) and not os.access(src.parent, os.W_OK)
            if not wal.is_file() or not is_readonly:
                raise
            with tempfile.TemporaryDirectory(prefix="t3-oc-ro-") as tmp_dir:
                scratch = Path(tmp_dir) / src.name
                shutil.copy2(src, scratch)
                shutil.copy2(wal, Path(f"{scratch}-wal"))
                shm = Path(f"{src}-shm")
                if shm.is_file():
                    shutil.copy2(shm, Path(f"{scratch}-shm"))
                _backup_from(scratch)
        os.utime(tmp_path, ns=(st.st_atime_ns, mtime_ns))
        tmp_path.replace(dst)
        return True
    finally:
        for suffix in ("", "-wal", "-shm"):
            Path(f"{tmp_name}{suffix}").unlink(missing_ok=True)


def _effective_mtime_ns(path: Path) -> int:
    mtime = path.stat().st_mtime_ns
    wal = Path(f"{path}-wal")
    if wal.is_file():
        wal_st = wal.stat()
        if wal_st.st_size > 0:
            mtime = max(mtime, wal_st.st_mtime_ns)
    return mtime


def _merge_base_cache(source_cache: Path, target_cache: Path) -> int:
    src_ver, src_base, src_doc = t3_usage_layout._storage_version_and_base(source_cache)
    copied = 0
    if src_ver is not None and src_base is not None:
        dst_ver, dst_base, dst_doc = t3_usage_layout._storage_version_and_base(target_cache)
        if dst_ver is not None and dst_base is not None and dst_ver == src_ver:
            covered = dst_doc.get("coveredSince") or src_doc.get("coveredSince")
            merged = t3_usage_layout._merge([src_doc, dst_doc], covered)
            t3_usage_layout._atomic_json(dst_base, merged)
            copied += 1
        elif dst_ver is None or src_ver > dst_ver:
            target_file = target_cache / src_base.name
            t3_usage_layout._atomic_json(target_file, src_doc)
            copied += 1
    rates = source_cache / "usage-model-rates.json"
    if t3_usage_layout._atomic_copy_newer(rates, target_cache / rates.name):
        copied += 1
    return copied


def build_volume_dir(source_dir: Path, target_dir: Path) -> dict[str, Any]:
    """Build or catch-up-union the ADR 0156 layout into target_dir without touching transcripts."""
    if not source_dir.is_dir():
        raise FileNotFoundError(f"Source directory does not exist: {source_dir}")
    target_dir.mkdir(parents=True, exist_ok=True)
    counts: dict[str, Any] = {
        "caches": 0, "opencode": 0, "conversations": 0, "source_bytes": 0, "built_bytes": 0,
    }

    src_cache = source_dir / "cache"
    dst_cache = target_dir / "cache"
    dst_cache.mkdir(parents=True, exist_ok=True)
    if src_cache.is_dir():
        counts["caches"] = _merge_base_cache(src_cache, dst_cache)

    src_opencode = source_dir / "opencode" / "opencode.db"
    dst_opencode_dir = target_dir / "opencode"
    dst_opencode_dir.mkdir(parents=True, exist_ok=True)
    if src_opencode.is_file():
        dst_legacy = dst_opencode_dir / "opencode-legacy.db"
        if not dst_legacy.is_file() or dst_legacy.stat().st_mtime_ns < _effective_mtime_ns(src_opencode):
            if _copy_consistent_sqlite(src_opencode, dst_legacy):
                counts["opencode"] += 1

    src_conv = source_dir / "conversations"
    dst_conv = target_dir / "conversations"
    dst_conv.mkdir(parents=True, exist_ok=True)
    if src_conv.is_dir():
        for src_db in sorted(src_conv.glob("*.db")):
            if not src_db.is_file():
                continue
            dst_db = dst_conv / src_db.name
            if dst_db.is_file() and dst_db.stat().st_mtime_ns >= _effective_mtime_ns(src_db):
                continue
            if t3_usage_slim.slim_antigravity_db(src_db, dst_db):
                counts["conversations"] += 1

    # Write the layout marker last so interrupted builds are never mistaken for complete.
    marker = target_dir / t3_usage_layout.MARKER
    tmp_marker = target_dir / f".{t3_usage_layout.MARKER}.tmp.{os.getpid()}"
    tmp_marker.write_text(f"{t3_usage_layout.LAYOUT_NAME}\n", encoding="utf-8")
    tmp_marker.replace(marker)

    counts["source_bytes"] = sum(p.stat().st_size for p in source_dir.rglob("*") if p.is_file())
    counts["built_bytes"] = sum(p.stat().st_size for p in target_dir.rglob("*") if p.is_file())
    return counts


def _prepare_merged_cache_dir(volume_dir: Path, work_dir: Path) -> Path | None:
    cache_dir = volume_dir / "cache"
    if not cache_dir.is_dir():
        return None
    merged = t3_usage_layout._merged_storage(cache_dir)
    ver = merged.get("version") if merged else None
    if ver is None:
        return None
    out_dir = work_dir / f"cache-{abs(hash(str(volume_dir)))}"
    out_dir.mkdir(parents=True, exist_ok=True)
    t3_usage_layout._atomic_json(out_dir / f"usage-scan-cache-v{ver}.json", merged)
    return out_dir


def _stage_transcripts_for_mode(
    volume_dir: Path,
    cache_keys: set[str],
    work_dir: Path,
    *,
    profile_mode: bool,
    has_profile: bool,
) -> dict[str, Path]:
    stage_root = work_dir / ("tx-profile" if profile_mode else "tx-default")
    specs = (
        ("claude", "/root/.claude/projects/", "/root/.claude-profile/projects/", ".claude-profile/projects" if profile_mode else ".claude/projects"),
        ("codex", "/root/.codex/sessions/", "/root/.codex-profile/sessions/", ".codex-profile/sessions" if profile_mode else ".codex/sessions"),
    )
    result: dict[str, Path] = {}
    for subdir, def_prefix, prof_prefix, rel_target in specs:
        src_dir = volume_dir / subdir
        if not src_dir.is_dir():
            continue
        dst_dir = stage_root / subdir
        dst_dir.mkdir(parents=True, exist_ok=True)
        for path in src_dir.rglob("*"):
            if not path.is_file():
                continue
            rel = path.relative_to(src_dir).as_posix()
            in_def = f"{def_prefix}{rel}" in cache_keys
            in_prof = f"{prof_prefix}{rel}" in cache_keys
            owner_is_prof = in_prof if (in_def != in_prof) else has_profile
            if in_def and in_prof:
                include = True
            elif in_def:
                include = not profile_mode
            elif in_prof:
                include = profile_mode
            else:
                include = profile_mode == owner_is_prof
            if include:
                out_file = dst_dir / rel
                out_file.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, out_file)
        result[rel_target] = dst_dir
    return result


def _query_volume(
    volume_dir: Path,
    scratch: Path,
    *,
    with_transcripts: bool,
    profile_mode: bool,
    has_profile: bool = False,
) -> dict[tuple[str, str, str], dict[str, Any]]:
    merged_cache = _prepare_merged_cache_dir(volume_dir, scratch)
    cache_keys: set[str] = set()
    if with_transcripts and (volume_dir / "cache").is_dir():
        cache_keys = set((t3_usage_layout._merged_storage(volume_dir / "cache").get("files") or {}).keys())
    env_overrides = {
        "ANTIGRAVITY_DATA_DIR": str(volume_dir / "conversations"),
        "OPENCODE_DATA_DIR": str(volume_dir / "opencode"),
    }
    if profile_mode:
        roots = {
            "/root/.claude-profile": ("CLAUDE_CONFIG_DIR", ".claude-profile"),
            "/root/.codex-profile": ("CODEX_HOME", ".codex-profile"),
        }
    else:
        roots = {
            "/root/.claude": ("CLAUDE_CONFIG_DIR", ".claude"),
            "/root/.codex": ("CODEX_HOME", ".codex"),
        }
    transcript_dirs = (
        _stage_transcripts_for_mode(
            volume_dir, cache_keys, scratch, profile_mode=profile_mode, has_profile=has_profile
        )
        if with_transcripts else None
    )
    summary = t3_usage_harness.usage_totals(
        cache_source=merged_cache,
        transcript_sources=transcript_dirs,
        provider_roots=roots,
        env_overrides=env_overrides,
    )
    return t3_usage_harness.provider_model_day_totals(summary)


def _cache_mode_flags(volume_dir: Path) -> tuple[bool, bool]:
    cache_dir = volume_dir / "cache"
    if not cache_dir.is_dir():
        return (True, False)
    keys = (t3_usage_layout._merged_storage(cache_dir).get("files") or {}).keys()
    has_default = any("/.claude/" in k or "/.codex/" in k for k in keys)
    has_profile = any("/.claude-profile/" in k or "/.codex-profile/" in k for k in keys)
    return (has_default or not has_profile, has_profile)


def verify_volume_dirs(full_dir: Path, built_dir: Path) -> dict[str, Any]:
    """Compare full vs built usage totals via the S2 T3 harness; raise on any mismatch."""
    def_full, prof_full = _cache_mode_flags(full_dir)
    def_built, prof_built = _cache_mode_flags(built_dir)
    has_default = def_full or def_built
    has_profile = prof_full or prof_built
    modes = [m for m, enabled in ((False, has_default), (True, has_profile)) if enabled] or [False]
    report: dict[str, Any] = {}
    with tempfile.TemporaryDirectory(prefix="t3-vol-verify-", ignore_cleanup_errors=True) as tmp_dir:
        scratch = Path(tmp_dir)
        for profile_mode in modes:
            label = "profile" if profile_mode else "default"
            full_totals = _query_volume(
                full_dir, scratch, with_transcripts=True, profile_mode=profile_mode, has_profile=has_profile
            )
            built_totals = _query_volume(
                built_dir, scratch, with_transcripts=False, profile_mode=profile_mode, has_profile=has_profile
            )
            if full_totals != built_totals:
                only_full = sorted(set(full_totals) - set(built_totals))
                only_built = sorted(set(built_totals) - set(full_totals))
                changed = sorted(
                    key for key in set(full_totals) & set(built_totals)
                    if full_totals[key] != built_totals[key]
                )
                raise UsageVerificationError(
                    f"Usage mismatch in {label} mode: only_full={only_full[:5]}, "
                    f"only_built={only_built[:5]}, changed={changed[:5]}"
                )
            report[label] = {
                "buckets": len(full_totals),
                "totals": [
                    {"provider": p, "model": m, "day": d, **vals}
                    for (p, m, d), vals in full_totals.items()
                ],
            }
    return report


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def copy_and_verify_tree(src_root: Path, dst_root: Path) -> dict[str, Any]:
    """Copy a directory tree into dst_root and verify count, sizes, and SHA-256 digests."""
    files = sorted(p for p in src_root.rglob("*") if p.is_file())
    total_bytes = 0
    for src in files:
        rel = src.relative_to(src_root)
        dst = dst_root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        if src.stat().st_size != dst.stat().st_size or _sha256(src) != _sha256(dst):
            raise RuntimeError(f"Backup verification mismatch for {rel}")
        total_bytes += src.stat().st_size
    dst_files = sorted(p.relative_to(dst_root) for p in dst_root.rglob("*") if p.is_file())
    src_rels = [p.relative_to(src_root) for p in files]
    if dst_files != src_rels:
        raise RuntimeError("Backup verification mismatch in file set")
    return {"files": len(files), "bytes": total_bytes, "verified": True}


_REMOTE_BACKUP_PY = """
import hashlib, json, os, pathlib, shutil
def digest(p):
    h = hashlib.sha256()
    with p.open('rb') as f:
        for c in iter(lambda: f.read(65536), b''):
            h.update(c)
    return h.hexdigest()
src_root, dst_root = pathlib.Path('/src'), pathlib.Path('/dst')
files = sorted(p for p in src_root.rglob('*') if p.is_file())
total = 0
for s in files:
    rel = s.relative_to(src_root)
    d = dst_root / rel
    d.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(s, d)
    assert s.stat().st_size == d.stat().st_size and digest(s) == digest(d), rel
    total += s.stat().st_size
assert sorted(p.relative_to(dst_root) for p in dst_root.rglob('*') if p.is_file()) == [p.relative_to(src_root) for p in files]
os.sync()
print(json.dumps({'files': len(files), 'bytes': total, 'verified': True}))
"""


def backup_modal_volume(
    source_volume: str = DEFAULT_T3_USAGE_VOLUME,
    target_volume: str = "t3code-usage-v1-backup",
    *,
    app_name: str = "t3-usage-volume-backup",
    client: Any = None,
) -> dict[str, Any]:
    """Back up a Modal Volume by mounting the source read-only inside an ephemeral Sandbox."""
    if source_volume == target_volume:
        raise ValueError("Source and target volumes must differ")
    modal = _volumes.modal
    lookup_kwargs: dict[str, Any] = {"create_if_missing": True}
    vol_kwargs: dict[str, Any] = {}
    dst_kwargs: dict[str, Any] = {"create_if_missing": True}
    sb_kwargs: dict[str, Any] = {}
    if client is not None:
        lookup_kwargs["client"] = client
        vol_kwargs["client"] = client
        dst_kwargs["client"] = client
        sb_kwargs["client"] = client

    src_vol = modal.Volume.from_name(source_volume, **vol_kwargs)
    dst_vol = modal.Volume.from_name(target_volume, **dst_kwargs)
    app = modal.App.lookup(app_name, **lookup_kwargs)
    sandbox = modal.Sandbox.create(
        "python3", "-c", _REMOTE_BACKUP_PY,
        app=app,
        image=modal.Image.debian_slim(python_version="3.12"),
        volumes={"/src": src_vol.with_mount_options(read_only=True), "/dst": dst_vol},
        timeout=1800,
        **sb_kwargs,
    )
    try:
        wait_rc = sandbox.wait()
        rc = getattr(sandbox, "returncode", None)
        if rc is None:
            rc = wait_rc
        stdout = sandbox.stdout.read() if hasattr(sandbox, "stdout") else ""
        stderr = sandbox.stderr.read() if hasattr(sandbox, "stderr") else ""
        if rc != 0:
            raise RuntimeError(f"Modal volume backup failed (rc={rc}): {stderr or stdout}")
        return json.loads(stdout.strip().splitlines()[-1])
    finally:
        sandbox.terminate()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Migrate and verify T3 Code usage volumes.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_backup = sub.add_parser("backup", help="Back up live Modal volume with read-only source mount.")
    p_backup.add_argument("--source", default=DEFAULT_T3_USAGE_VOLUME)
    p_backup.add_argument("--target", required=True)

    p_build = sub.add_parser("build", help="Build or catch-up-union ADR 0156 layout into target dir.")
    p_build.add_argument("source_dir", type=Path)
    p_build.add_argument("target_dir", type=Path)

    p_verify = sub.add_parser("verify", help="Verify full vs built usage totals with T3 harness.")
    p_verify.add_argument("full_dir", type=Path)
    p_verify.add_argument("built_dir", type=Path)

    args = parser.parse_args(argv)
    if args.command == "backup":
        print(json.dumps(backup_modal_volume(args.source, args.target), indent=2))
        return 0
    if args.command == "build":
        print(json.dumps(build_volume_dir(args.source_dir, args.target_dir), indent=2))
        return 0
    try:
        print(json.dumps(verify_volume_dirs(args.full_dir, args.built_dir), indent=2))
        return 0
    except UsageVerificationError as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
