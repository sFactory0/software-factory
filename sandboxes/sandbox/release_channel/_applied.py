"""Applied Official Release marker used for downgrade protection (ADR 0218, ADR 0248)."""

from __future__ import annotations

import json
import time
from typing import Any


def applied_release(cache_dir):
    target = cache_dir / "applied.json"
    if not target.is_file():
        return None
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def applied_version(cache_dir) -> str | None:
    applied = applied_release(cache_dir)
    version = str((applied or {}).get("version") or "").strip()
    return version or None


def record_applied_fields(
    cache_dir,
    *,
    version: str,
    commit: str,
    release_tag: str,
    manifest_url: str,
    fingerprint: str,
) -> dict[str, Any]:
    cache_dir.mkdir(parents=True, exist_ok=True)
    record = {
        "version": version,
        "commit": commit,
        "release_tag": release_tag,
        "manifest_url": manifest_url,
        "fingerprint": fingerprint,
        "applied_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    target = cache_dir / "applied.json"
    temp = target.with_suffix(".tmp")
    temp.write_text(json.dumps(record, sort_keys=True), encoding="utf-8")
    temp.chmod(0o600)
    temp.replace(target)
    return record
