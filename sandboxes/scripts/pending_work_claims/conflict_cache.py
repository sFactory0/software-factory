"""Local Conflict-Check Cache storage, hashing, pair tracking, and local query operations.

Stores open issues and pull requests outside every git repository (default:
``~/.config/software-factory/conflict-cache/<owner>__<repo>-<hash8>/cache.json``, mode ``0600``),
serialized by ``exclusive_lock`` and written atomically.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Any

from .locks import DEFAULT_LOCK_DIR, LOCK_POLL_SECONDS, LOCK_WAIT_SECONDS, exclusive_lock
from .model import CLAIM_LABEL, UsageError

DEFAULT_CACHE_DIR = DEFAULT_LOCK_DIR / "conflict-cache"
CACHE_LOCK_FILE = "sync.lock"
CACHE_FILE_NAME = "cache.json"
SCHEMA_VERSION = 1
REPO_NAME = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
HEX_SHA256 = re.compile(r"^[0-9a-f]{64}$")
PAIR_KEY = re.compile(r"^([1-9]\d*):([1-9]\d*)$")


def parse_instant(text: str) -> datetime:
    parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError(f"timestamp missing timezone: {text!r}")
    return parsed


def parse_expected_hashes(text: str) -> dict[int, str]:
    """Parse ``id=sha256,id=sha256`` into a validated ``{id: sha256}`` mapping."""
    if not text.strip():
        raise UsageError("--expected-hashes must be a non-empty comma-separated list of id=sha256 entries")
    result: dict[int, str] = {}
    for entry in text.split(","):
        raw_id, sep, raw_hash = entry.partition("=")
        if not sep or not re.fullmatch(r"[1-9]\d*", raw_id) or not HEX_SHA256.fullmatch(raw_hash):
            raise UsageError(f"invalid --expected-hashes entry {entry!r} (expected positive_id=<64-hex-sha256>)")
        number = int(raw_id)
        if number in result:
            raise UsageError(f"duplicate ID #{number} in --expected-hashes")
        result[number] = raw_hash
    return result


def split_repo(repo: str) -> tuple[str, str]:
    if not REPO_NAME.fullmatch(repo):
        raise UsageError(f"invalid repository name: {repo!r} (expected owner/name)")
    owner, name = repo.split("/", 1)
    if owner in {".", ".."} or name in {".", ".."}:
        raise UsageError(f"invalid repository name: {repo!r} (expected owner/name)")
    return owner, name


def cache_dir_for_repo(repo: str, cache_dir: Path | None = None) -> Path:
    """Return the per-repository cache directory outside every git checkout."""
    owner, name = split_repo(repo)
    digest = hashlib.sha256(repo.encode("utf-8")).hexdigest()[:8]
    root = cache_dir if cache_dir is not None else DEFAULT_CACHE_DIR
    return root / f"{owner}__{name}-{digest}"


def canonical_blocked_by(raw: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    by_number = {int(entry["number"]): str(entry["state"]).upper() for entry in raw or []}
    return [{"number": number, "state": by_number[number]} for number in sorted(by_number)]


def content_hash(item: dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 over conflict-relevant fields (excluding ``claimed`` and comments)."""
    payload = {
        "kind": item["kind"],
        "state": str(item["state"]).upper(),
        "title": item["title"],
        "body": item["body"],
        "labels": sorted(label for label in item["labels"] if label != CLAIM_LABEL),
        "blocked_by": canonical_blocked_by(item.get("blocked_by")),
        "is_draft": bool(item.get("is_draft", False)),
        "base_ref": item.get("base_ref") or "",
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def pair_key(first: int, second: int) -> tuple[str, int, int]:
    lo, hi = (first, second) if first < second else (second, first)
    return f"{lo}:{hi}", lo, hi


def prune_pairs_for(pairs: dict[str, Any], number: int) -> None:
    target = str(number)
    for key in [k for k in pairs if k.split(":", 1)[0] == target or k.split(":", 1)[1] == target]:
        del pairs[key]


def empty_cache(repo: str) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "repo": repo,
        "issue_cursor": None,
        "pr_cursor": None,
        "items": {},
        "checked_pairs": {},
    }


def load_cache(path: Path, repo: str) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if (
            not isinstance(data, dict)
            or isinstance(data.get("schema_version"), bool)
            or data.get("schema_version") != SCHEMA_VERSION
            or data.get("repo") != repo
        ):
            return None
        items = data.get("items")
        pairs = data.get("checked_pairs")
        if not isinstance(items, dict) or not isinstance(pairs, dict):
            return None
        for key, row in items.items():
            if (
                not isinstance(row, dict)
                or isinstance(row.get("number"), bool)
                or str(row["number"]) != key
                or row.get("state") != "OPEN"
                or not isinstance(row["content_hash"], str)
            ):
                return None
            if (
                row.get("kind") not in {"issue", "pr"}
                or not isinstance(row["labels"], list)
                or any(not isinstance(label, str) for label in row["labels"])
                or not isinstance(row["title"], str)
                or not isinstance(row["body"], str)
                or not isinstance(row["updated_at"], str)
                or not isinstance(row.get("blocked_by", []), list)
            ):
                return None
            for blocker in row.get("blocked_by", []):
                if (
                    not isinstance(blocker, dict)
                    or isinstance(blocker.get("number"), bool)
                    or not isinstance(blocker.get("number"), int)
                    or not isinstance(blocker.get("state"), str)
                ):
                    return None
            parse_instant(row["updated_at"])
            created_at = row.get("created_at")
            if created_at is not None:
                if not isinstance(created_at, str):
                    return None
                parse_instant(created_at)
        for cursor_key in ("issue_cursor", "pr_cursor"):
            cursor = data.get(cursor_key)
            if cursor is not None:
                if not isinstance(cursor, str):
                    return None
                parse_instant(cursor)
        for key, pair in pairs.items():
            match = PAIR_KEY.fullmatch(key) if isinstance(key, str) else None
            if not match or int(match.group(1)) >= int(match.group(2)) or not isinstance(pair, dict):
                return None
            hashes = pair.get("hashes")
            if not isinstance(hashes, list) or len(hashes) != 2 or any(not isinstance(h, str) for h in hashes):
                return None
        return data
    except (OSError, ValueError, KeyError, TypeError):
        return None


def write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path.parent, 0o700)
    encoded = json.dumps(data, sort_keys=True, indent=2).encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=".cache-", suffix=".tmp", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        os.chmod(tmp_path, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def require_cache_path(repo: str, cache_dir: Path | None) -> Path:
    cache_path = cache_dir_for_repo(repo, cache_dir) / CACHE_FILE_NAME
    if not cache_path.exists():
        raise UsageError(f"conflict cache missing or corrupt for {repo}; run conflict-cache sync first")
    return cache_path


def require_cache(repo: str, cache_dir: Path | None) -> tuple[Path, dict[str, Any]]:
    cache_path = require_cache_path(repo, cache_dir)
    cache = load_cache(cache_path, repo)
    if cache is None:
        raise UsageError(f"conflict cache missing or corrupt for {repo}; run conflict-cache sync first")
    return cache_path, cache


_require_cache_path = require_cache_path
_require_cache = require_cache


def _excerpt(body: str, limit: int) -> str:
    collapsed = " ".join(body.split())
    if len(collapsed) <= limit:
        return collapsed
    return collapsed[: max(0, limit - 3)].rstrip() + "..."


def _compact_row(item: dict[str, Any], excerpt_chars: int) -> dict[str, Any]:
    return {
        "number": item["number"],
        "kind": item["kind"],
        "title": item["title"],
        "labels": [label for label in item["labels"] if label != CLAIM_LABEL],
        "blocked_by": item.get("blocked_by") or [],
        "is_draft": bool(item.get("is_draft", False)),
        "base_ref": item.get("base_ref") or "",
        "url": item.get("url") or "",
        "excerpt": _excerpt(item["body"], excerpt_chars),
        "content_hash": item["content_hash"],
    }


def _pair_is_fresh(cache: dict[str, Any], first: dict[str, Any], second: dict[str, Any]) -> bool:
    key, lo, hi = pair_key(first["number"], second["number"])
    record = cache["checked_pairs"].get(key)
    if not isinstance(record, dict):
        return False
    expected_lo = first["content_hash"] if first["number"] == lo else second["content_hash"]
    expected_hi = first["content_hash"] if first["number"] == hi else second["content_hash"]
    return record.get("hashes") == [expected_lo, expected_hi]


def build_index(
    repo: str,
    *,
    for_ids: tuple[int, ...],
    cache_dir: Path | None = None,
    excerpt_chars: int = 240,
    wait_seconds: float = LOCK_WAIT_SECONDS,
    poll_seconds: float = LOCK_POLL_SECONDS,
) -> dict[str, Any]:
    """Return full entries for ``for_ids``, compact rows for unchecked items, and skipped pairs."""
    if not for_ids:
        raise UsageError("--for requires at least one positive integer ID")
    if excerpt_chars < 0:
        raise UsageError("--excerpt-chars must be non-negative")
    cache_path = _require_cache_path(repo, cache_dir)
    lock_path = cache_path.parent / CACHE_LOCK_FILE
    with exclusive_lock(lock_path, wait_seconds=wait_seconds, poll_seconds=poll_seconds):
        cache_path, cache = _require_cache(repo, cache_dir)
        items = cache["items"]
        in_hand = [items[str(n)] for n in for_ids if str(n) in items]
        missing = [n for n in for_ids if str(n) not in items]
        candidates: dict[int, dict[str, Any]] = {}
        skipped_pairs: list[dict[str, int]] = []
        seen_skipped: set[str] = set()
        expected_hashes: dict[str, str] = {str(item["number"]): item["content_hash"] for item in in_hand}
        for focus in in_hand:
            for other in items.values():
                if other["number"] == focus["number"]:
                    continue
                if _pair_is_fresh(cache, focus, other):
                    key, lo, hi = pair_key(focus["number"], other["number"])
                    if key not in seen_skipped:
                        seen_skipped.add(key)
                        skipped_pairs.append({"a": lo, "b": hi})
                    continue
                row = candidates.get(other["number"])
                if row is None:
                    row = _compact_row(other, excerpt_chars)
                    row["unchecked_for"] = []
                    candidates[other["number"]] = row
                    expected_hashes[str(other["number"])] = other["content_hash"]
                row["unchecked_for"].append(focus["number"])
    return {
        "repo": repo,
        "cache_file": str(cache_path),
        "in_hand": in_hand,
        "missing": missing,
        "to_check": [candidates[number] for number in sorted(candidates)],
        "skipped_pairs": sorted(skipped_pairs, key=lambda pair: (pair["a"], pair["b"])),
        "expected_hashes": expected_hashes,
    }


def show_items(
    repo: str,
    *,
    ids: tuple[int, ...],
    cache_dir: Path | None = None,
    wait_seconds: float = LOCK_WAIT_SECONDS,
    poll_seconds: float = LOCK_POLL_SECONDS,
) -> dict[str, Any]:
    """Return full cached entries for the requested IDs (no GitHub calls)."""
    if not ids:
        raise UsageError("--ids requires at least one positive integer ID")
    cache_path = _require_cache_path(repo, cache_dir)
    lock_path = cache_path.parent / CACHE_LOCK_FILE
    with exclusive_lock(lock_path, wait_seconds=wait_seconds, poll_seconds=poll_seconds):
        cache_path, cache = _require_cache(repo, cache_dir)
        items = [cache["items"][str(n)] for n in ids if str(n) in cache["items"]]
        missing = [n for n in ids if str(n) not in cache["items"]]
    return {"repo": repo, "cache_file": str(cache_path), "items": items, "missing": missing}


def search_items(
    repo: str,
    *,
    query: str,
    cache_dir: Path | None = None,
    snippet_chars: int = 200,
    max_results: int = 25,
    wait_seconds: float = LOCK_WAIT_SECONDS,
    poll_seconds: float = LOCK_POLL_SECONDS,
) -> dict[str, Any]:
    """Search cached open titles and bodies case-insensitively and return short matching snippets."""
    needle = query.strip().lower()
    if not needle:
        raise UsageError("--query must be non-empty")
    if snippet_chars < 0:
        raise UsageError("--snippet-chars must be non-negative")
    if max_results < 1:
        raise UsageError("--max-results must be a positive integer")
    cache_path = _require_cache_path(repo, cache_dir)
    lock_path = cache_path.parent / CACHE_LOCK_FILE
    with exclusive_lock(lock_path, wait_seconds=wait_seconds, poll_seconds=poll_seconds):
        cache_path, cache = _require_cache(repo, cache_dir)
        matches = []
        for number in sorted(int(key) for key in cache["items"]):
            item = cache["items"][str(number)]
            haystack = f"{item['title']}\n{item['body']}"
            pos = haystack.lower().find(needle)
            if pos < 0:
                continue
            start = max(0, pos - snippet_chars // 2)
            end = min(len(haystack), pos + len(needle) + snippet_chars // 2)
            snippet = " ".join(haystack[start:end].split())
            if start > 0:
                snippet = "..." + snippet
            if end < len(haystack):
                snippet = snippet + "..."
            matches.append({"number": item["number"], "kind": item["kind"], "title": item["title"], "snippet": snippet})
            if len(matches) >= max_results:
                break
    return {"repo": repo, "cache_file": str(cache_path), "query": query, "matches": matches}


def mark_checked(
    repo: str,
    *,
    for_ids: tuple[int, ...],
    expected_hashes: dict[int, str],
    against_ids: tuple[int, ...] = (),
    mark_all: bool = False,
    cache_dir: Path | None = None,
    checked_at: datetime | None = None,
    wait_seconds: float = LOCK_WAIT_SECONDS,
    poll_seconds: float = LOCK_POLL_SECONDS,
) -> dict[str, Any]:
    """Record checked pairs only when both items' current hashes match ``expected_hashes``."""
    if not for_ids:
        raise UsageError("--for requires at least one positive integer ID")
    if bool(against_ids) == mark_all:
        raise UsageError("pass exactly one of --against <n,...> or --all")
    if not expected_hashes:
        raise UsageError("--expected-hashes is required to pin the inspected snapshot")
    cache_path = _require_cache_path(repo, cache_dir)
    lock_path = cache_path.parent / CACHE_LOCK_FILE
    stamp = (checked_at or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with exclusive_lock(lock_path, wait_seconds=wait_seconds, poll_seconds=poll_seconds):
        cache_path, cache = _require_cache(repo, cache_dir)
        items = cache["items"]
        targets = sorted(int(k) for k in items) if mark_all else list(against_ids)
        seen_pairs: set[str] = set()
        recorded_pairs = 0
        skipped_stale: list[dict[str, int]] = []
        for first_id in for_ids:
            first = items.get(str(first_id))
            first_ok = first is not None and expected_hashes.get(first_id) == first["content_hash"]
            for second_id in targets:
                if second_id == first_id:
                    continue
                key, lo, hi = pair_key(first_id, second_id)
                if key in seen_pairs:
                    continue
                seen_pairs.add(key)
                second = items.get(str(second_id))
                second_ok = second is not None and expected_hashes.get(second_id) == second["content_hash"]
                if not (first_ok and second_ok):
                    skipped_stale.append({"a": lo, "b": hi})
                    continue
                hash_lo = first["content_hash"] if first_id == lo else second["content_hash"]
                hash_hi = first["content_hash"] if first_id == hi else second["content_hash"]
                cache["checked_pairs"][key] = {"hashes": [hash_lo, hash_hi], "checked_at": stamp}
                recorded_pairs += 1
        if recorded_pairs:
            write_json_atomic(cache_path, cache)
    return {
        "repo": repo,
        "cache_file": str(cache_path),
        "recorded_pairs": recorded_pairs,
        "skipped_stale": sorted(skipped_stale, key=lambda pair: (pair["a"], pair["b"])),
        "checked_pairs": len(cache["checked_pairs"]),
    }
