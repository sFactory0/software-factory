#!/usr/bin/env python3
"""T3 Code persistent usage synchronizer (local cache, Factory Host HTTP API, ADR 0156)."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import logging
import os
from pathlib import Path
import signal
import sys
import tarfile
import tempfile
import time
from typing import Any, Callable
import urllib.error
import urllib.parse
import urllib.request

try:
    from shared import t3_usage_layout, t3_usage_slim
except ImportError:  # Installed as a standalone script beside its helper.
    import t3_usage_layout
    import t3_usage_slim

logger = logging.getLogger("t3-usage-sync")

DEFAULT_STORAGE_DIR = Path(os.environ.get("T3_STORAGE_DIR", "/root/.t3-storage"))
DEFAULT_USERDATA_DIR = Path(os.environ.get("T3_USERDATA_DIR", "/root/.t3/userdata"))
DEFAULT_INTERVAL_SECS = int(os.environ.get("T3_SYNC_INTERVAL", "30"))
ACK_FILE = ".t3-usage-sync-ack.json"
BUNDLE_CHUNK_BYTES = 32 * 1024 * 1024
BUNDLE_CHUNK_ITEMS = 64

HttpOpener = Callable[[urllib.request.Request, float], tuple[int, dict[str, str], bytes]]


def _default_http_open(request: urllib.request.Request, timeout: float) -> tuple[int, dict[str, str], bytes]:
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            return int(resp.status), {k.lower(): v for k, v in resp.headers.items()}, resp.read()
    except urllib.error.HTTPError as exc:
        body = exc.read() if exc.fp is not None else b""
        hdrs = {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {}
        return int(exc.code), hdrs, body


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _atomic_write(dest: Path, data: bytes, *, mtime_ns: int | None = None) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dest.name}.tmp-", dir=str(dest.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if mtime_ns is not None and mtime_ns > 0:
            os.utime(tmp_path, ns=(mtime_ns, mtime_ns))
        os.replace(tmp_path, dest)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _bundle_chunks(remote_files: dict[str, dict[str, Any]], needed: list[str]) -> list[list[str]]:
    chunks: list[list[str]] = []
    current: list[str] = []
    cur_bytes = 0
    for rel in sorted(needed):
        size = int((remote_files.get(rel) or {}).get("size") or 0)
        if current and (cur_bytes + size > BUNDLE_CHUNK_BYTES or len(current) >= BUNDLE_CHUNK_ITEMS):
            chunks.append(current)
            current, cur_bytes = [], 0
        current.append(rel)
        cur_bytes += size
    return [*chunks, current] if current else chunks


class T3UsageSync:
    """Synchronizes T3 Code usage records with local storage and the Factory Host usage API."""

    def __init__(
        self,
        storage_dir: Path | str = DEFAULT_STORAGE_DIR,
        userdata_dir: Path | str = DEFAULT_USERDATA_DIR,
        sync_interval: int = DEFAULT_INTERVAL_SECS,
        home_dir: Path | str | None = None,
        *,
        usage_url: str | None = None,
        usage_token: str | None = None,
        writer_id: str | None = None,
        http_opener: HttpOpener | None = None,
    ) -> None:
        self.storage_dir = Path(storage_dir)
        self.userdata_dir = Path(userdata_dir)
        self.interval = sync_interval
        self.home_dir = Path(home_dir) if home_dir else Path.home()
        self._running = True
        self._warned = False

        env_url = usage_url if usage_url is not None else os.environ.get("T3_USAGE_URL", "")
        env_tok = usage_token if usage_token is not None else os.environ.get("T3_USAGE_TOKEN", "")
        env_writer = writer_id if writer_id is not None else os.environ.get("T3_USAGE_WRITER_ID", "")
        self.remote_url = (env_url or "").strip().rstrip("/")
        self.remote_token = (env_tok or "").strip()
        self.writer_id = (env_writer or "").strip() or None
        self._http_open: HttpOpener = http_opener or _default_http_open

        self.storage_conversations = self.storage_dir / "conversations"
        self.storage_cache = self.storage_dir / "cache"
        self.storage_opencode = self.storage_dir / "opencode"

    @property
    def remote_enabled(self) -> bool:
        return bool(self.remote_url and self.remote_token)

    def _effective_writer_id(self) -> str:
        return self.writer_id or t3_usage_layout.sandbox_name()

    def marked(self) -> bool:
        """True when storage carries the layout marker. An unmarked directory is never written to."""
        if t3_usage_layout.active(self.storage_dir):
            return True
        if not self._warned:
            logger.warning(
                "Storage %s has no %s layout marker; leaving it untouched.",
                self.storage_dir,
                t3_usage_layout.LAYOUT_NAME,
            )
            self._warned = True
        return False

    def ensure_storage_dirs(self) -> None:
        """Ensures local `records-1` usage subdirectories exist."""
        for d in (self.storage_conversations, self.storage_cache / "deltas", self.storage_opencode):
            d.mkdir(parents=True, exist_ok=True)

    def _ensure_remote_layout(self) -> None:
        self.ensure_storage_dirs()
        marker = self.storage_dir / t3_usage_layout.MARKER
        if not marker.is_file():
            _atomic_write(marker, f"{t3_usage_layout.LAYOUT_NAME}\n".encode("utf-8"))

    def _load_ack(self) -> dict[str, str]:
        raw = t3_usage_layout._load(self.userdata_dir / ACK_FILE)
        return {str(k): str(v) for k, v in raw.items() if isinstance(v, str)}

    def _save_ack(self, ack: dict[str, str]) -> None:
        self.userdata_dir.mkdir(parents=True, exist_ok=True)
        t3_usage_layout._atomic_json(self.userdata_dir / ACK_FILE, ack)

    def _http_call(
        self, method: str, path: str, *, body: bytes | None = None, headers: dict[str, str] | None = None, timeout: float = 120.0
    ) -> tuple[int, dict[str, str], bytes]:
        req_headers = {"Authorization": f"Bearer {self.remote_token}", **(headers or {})}
        req = urllib.request.Request(f"{self.remote_url}/{path.lstrip('/')}", data=body, headers=req_headers, method=method)
        return self._http_open(req, timeout)

    def _local_storage_files(self) -> list[tuple[str, Path]]:
        out: list[tuple[str, Path]] = []
        if self.storage_cache.is_dir():
            out.extend((f"cache/{p.name}", p) for p in self.storage_cache.glob("*.json") if p.is_file())
            if (deltas := self.storage_cache / "deltas").is_dir():
                out.extend((f"cache/deltas/{p.name}", p) for p in deltas.glob("*.json") if p.is_file())
        if self.storage_conversations.is_dir():
            out.extend(
                (f"conversations/{p.name}", p)
                for p in self.storage_conversations.glob("*.db")
                if p.is_file() and not p.name.startswith(".")
            )
        if self.storage_opencode.is_dir():
            out.extend((f"opencode/{p.name}", p) for p in self.storage_opencode.glob("opencode*.db") if p.is_file())
        return out

    def _prune_stale_local_files(self, remote_files: dict[str, dict[str, Any]], ack: dict[str, str], writer: str) -> None:
        protected = {t3_usage_layout.MARKER, f"cache/deltas/{writer}.json", f"opencode/opencode-{writer}.db"}
        for rel, path in self._local_storage_files():
            if rel in remote_files or rel in protected:
                continue
            if rel.startswith(("conversations/", "opencode/")) or (rel == "cache/usage-model-rates.json" and rel not in ack):
                continue  # Usage Copies stay until age pruning (ADR 0156 decision 4); unsynced rates wait for upload.
            path.unlink(missing_ok=True)
            ack.pop(rel, None)

    def _collect_needed_pulls(self, remote_files: dict[str, dict[str, Any]], ack: dict[str, str], writer: str) -> list[str]:
        needed: list[str] = []
        for rel, meta in remote_files.items():
            dest = self.storage_dir / rel
            remote_sha = str(meta.get("sha256") or "")
            if dest.is_file():
                local_sha = _sha256_bytes(dest.read_bytes())
                if local_sha == remote_sha:
                    ack[rel] = local_sha
                    continue
                is_own = rel in (f"cache/deltas/{writer}.json", f"opencode/opencode-{writer}.db")
                is_newer = (
                    (rel.startswith("conversations/") or rel == "cache/usage-model-rates.json")
                    and ack.get(rel) != local_sha
                    and dest.stat().st_mtime_ns > int(meta.get("mtime_ns") or 0)
                )
                if is_own or is_newer:
                    continue
            needed.append(rel)
        return needed

    def _pull_from_host(self) -> None:
        try:
            status_code, _hdrs, raw = self._http_call("GET", "/manifest")
            if status_code >= 400:
                logger.warning("Host manifest fetch returned HTTP %s; using local cache", status_code)
                self._ensure_remote_layout()
                return
            manifest = json.loads(raw.decode("utf-8"))
            if not isinstance(manifest, dict) or not isinstance(manifest.get("files"), list):
                raise ValueError("manifest has no files list")  # Refused like an HTTP error: nothing is pruned.
        except Exception as exc:
            logger.warning("Could not fetch T3 usage manifest from host: %s", exc)
            self._ensure_remote_layout()
            return

        self._ensure_remote_layout()
        writer = self._effective_writer_id()
        ack = self._load_ack()
        remote_files = {str(i["path"]): i for i in manifest.get("files", []) if isinstance(i, dict) and i.get("path")}
        self._prune_stale_local_files(remote_files, ack, writer)
        needed = self._collect_needed_pulls(remote_files, ack, writer)

        if needed:
            had_cache = any(self.storage_cache.glob("usage-scan-cache-v*.json"))
            if not had_cache or len(needed) >= 4:
                self._pull_bundle(remote_files, set(needed), ack)
            else:
                self._pull_individual(remote_files, needed, ack)
        self._save_ack(ack)

    def _pull_bundle(self, remote_files: dict[str, dict[str, Any]], needed_set: set[str], ack: dict[str, str]) -> None:
        chunks = _bundle_chunks(remote_files, list(needed_set))
        queries = (
            ["/bundle"]
            if len(chunks) <= 1 and len(needed_set) == len(remote_files)
            else ["/bundle?" + urllib.parse.urlencode([("paths", rel) for rel in chunk]) for chunk in chunks]
        )
        for query in queries:
            status_code, _hdrs, raw = self._http_call("GET", query)
            if status_code >= 400:
                logger.warning("Host bundle fetch returned HTTP %s", status_code)
                continue
            with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tar:
                for member in tar.getmembers():
                    if not member.isreg() or member.issym() or member.islnk():
                        continue
                    rel = member.name.lstrip("/")
                    if rel not in needed_set or ".." in Path(rel).parts or rel.startswith("/"):
                        continue
                    extracted = tar.extractfile(member)
                    if extracted is None:
                        continue
                    data = extracted.read()
                    meta = remote_files.get(rel, {})
                    mtime_ns = int(meta.get("mtime_ns") or 0) or (int(member.mtime * 1_000_000_000) if member.mtime else None)
                    _atomic_write(self.storage_dir / rel, data, mtime_ns=mtime_ns)
                    ack[rel] = str(meta.get("sha256") or _sha256_bytes(data))

    def _pull_individual(self, remote_files: dict[str, dict[str, Any]], needed: list[str], ack: dict[str, str]) -> None:
        for rel in needed:
            status_code, hdrs, data = self._http_call("GET", f"/files/{urllib.parse.quote(rel, safe='/')}")
            if status_code >= 400:
                logger.warning("Host file fetch for %s returned HTTP %s", rel, status_code)
                continue
            meta = remote_files.get(rel, {})
            hdr_mtime = hdrs.get("x-mtime-ns")
            mtime_ns = int(hdr_mtime) if hdr_mtime and hdr_mtime.isdigit() else int(meta.get("mtime_ns") or 0)
            _atomic_write(self.storage_dir / rel, data, mtime_ns=mtime_ns or None)
            ack[rel] = hdrs.get("x-sha256") or str(meta.get("sha256") or _sha256_bytes(data))

    def _push_candidates(self, writer: str) -> list[tuple[str, Path]]:
        items: list[tuple[str, Path]] = []
        for rel, path in (
            (f"cache/deltas/{writer}.json", self.storage_cache / "deltas" / f"{writer}.json"),
            ("cache/usage-model-rates.json", self.storage_cache / "usage-model-rates.json"),
            (f"opencode/opencode-{writer}.db", self.storage_opencode / f"opencode-{writer}.db"),
        ):
            if path.is_file() and path.stat().st_size > 0:
                items.append((rel, path))
        if self.storage_conversations.is_dir():
            for conv in sorted(self.storage_conversations.glob("*.db")):
                if conv.is_file() and not conv.name.startswith(".") and conv.stat().st_size > 0:
                    items.append((f"conversations/{conv.name}", conv))
        return items

    def _push_to_host(self) -> int:
        ack = self._load_ack()
        uploaded = 0
        for rel, path in self._push_candidates(self._effective_writer_id()):
            data = path.read_bytes()
            sha = _sha256_bytes(data)
            if ack.get(rel) == sha:
                continue
            hdrs = {
                "Content-Type": "application/json" if rel.endswith(".json") else "application/octet-stream",
                "X-Sha256": sha,
                "X-Mtime-Ns": str(path.stat().st_mtime_ns),
            }
            try:
                status_code, _rh, resp_body = self._http_call(
                    "PUT", f"/files/{urllib.parse.quote(rel, safe='/')}", body=data, headers=hdrs
                )
            except Exception as exc:
                logger.warning("Upload of %s failed (%s); keeping local copy for retry", rel, exc)
                break
            if 200 <= status_code < 300:
                ack[rel] = sha
                self._save_ack(ack)
                uploaded += 1
            elif status_code in (401, 429) or status_code >= 500:
                logger.warning("Upload of %s deferred (HTTP %s); keeping local copy for retry", rel, status_code)
                break
            else:
                logger.warning("Upload of %s rejected (HTTP %s): %s", rel, status_code, resp_body.decode("utf-8", errors="ignore")[:200])
        return uploaded

    def find_live_antigravity_conv_dirs(self) -> list[Path]:
        """Locates active Antigravity ACP conversation directories."""
        dirs: list[Path] = []
        p1 = self.userdata_dir / "providers" / "antigravity"
        if p1.is_dir():
            for child in p1.iterdir():
                acp_conv = child / "antigravity-acp" / "conversations"
                if acp_conv.is_dir() and acp_conv not in dirs:
                    dirs.append(acp_conv)
        for sub in (".gemini/antigravity-acp/conversations", ".gemini/antigravity-cli/conversations"):
            candidate = self.home_dir / sub
            if candidate.is_dir() and candidate not in dirs:
                dirs.append(candidate)
        return dirs

    def hydrate(self) -> dict[str, int]:
        """Hydrates the usage cache from local/host storage before T3 starts."""
        counts = {"caches": 0, "conversations": 0, "transcripts": 0}
        if self.remote_enabled:
            self._pull_from_host()
        if not self.storage_dir.is_dir():
            logger.info("Storage directory %s not found; skipping hydration", self.storage_dir)
            return counts
        if not self.marked():
            return counts

        self.userdata_dir.mkdir(parents=True, exist_ok=True)
        # Copies pulled from the Factory Host may predate the usage-only format; make them usage-only here.
        t3_usage_slim.normalize_storage(self.storage_dir, self.userdata_dir)
        t3_usage_layout.hydrate(self, counts)
        logger.info(
            "Hydration complete: %d cache files, %d conversations, %d transcripts restored",
            counts["caches"], counts["conversations"], counts["transcripts"],
        )
        return counts

    def sync(self) -> dict[str, int]:
        """Flushes this sandbox's usage records locally and uploads deltas to the Factory Host."""
        counts = {"caches": 0, "conversations": 0, "transcripts": 0}
        if self.remote_enabled and not t3_usage_layout.active(self.storage_dir):
            self._ensure_remote_layout()
        if not self.storage_dir.is_dir() or not self.marked():
            return counts

        self.ensure_storage_dirs()
        t3_usage_layout.sync_cache(self, counts, name=self.writer_id)
        t3_usage_slim.sync_antigravity_slim(self, counts)
        t3_usage_layout.sync_opencode(self, counts, name=self.writer_id)
        # Only usage-only copies may leave the sandbox: anything still carrying text is rewritten before the push.
        t3_usage_slim.normalize_storage(self.storage_dir, self.userdata_dir)
        if self.remote_enabled:
            self._push_to_host()

        try:
            os.sync()
        except AttributeError:
            pass
        return counts

    def status(self) -> dict[str, Any]:
        """Returns status of local persistent storage, layout state, and remote sync."""
        storage_mounted = self.storage_dir.is_dir()
        conv_count = len(list(self.storage_conversations.glob("*.db*"))) if self.storage_conversations.is_dir() else 0
        cache_count = len(list(self.storage_cache.glob("*.json"))) if self.storage_cache.is_dir() else 0
        live_conv_count = sum(len(list(d.glob("*.db*"))) for d in self.find_live_antigravity_conv_dirs())
        live_cache_count = len(list(self.userdata_dir.glob("usage-*.json"))) if self.userdata_dir.is_dir() else 0
        result: dict[str, Any] = {
            "storage_dir": str(self.storage_dir),
            "storage_mounted": storage_mounted,
            "persisted_conversations": conv_count,
            "persisted_cache_files": cache_count,
            "live_conversations": live_conv_count,
            "live_cache_files": live_cache_count,
            "layout": t3_usage_layout.LAYOUT_NAME if t3_usage_layout.active(self.storage_dir) else "none",
        }
        result["deltas"], result["opencode_files"] = t3_usage_layout.details(self.storage_dir)
        if self.remote_enabled:
            writer = self._effective_writer_id()
            ack = self._load_ack()
            pending = sum(1 for rel, p in self._push_candidates(writer) if ack.get(rel) != _sha256_bytes(p.read_bytes()))
            result["remote"] = {
                "enabled": True, "url": self.remote_url, "writer_id": writer, "acked_files": len(ack), "pending_files": pending,
            }
        return result

    def prune(self, *, now: float | None = None) -> int:
        """Prune expired usage artifacts according to T3 settings."""
        return t3_usage_slim.prune_storage(self.storage_dir, self.userdata_dir, now=now)

    def run_daemon(self) -> None:
        """Runs the continuous synchronization loop."""
        logger.info(
            "Starting T3 usage sync daemon (storage: %s, userdata: %s, interval: %ds)",
            self.storage_dir, self.userdata_dir, self.interval,
        )

        def _handle_signal(signum: int, _frame: object) -> None:
            logger.info("Received signal %d; performing final sync and exiting...", signum)
            self._running = False

        signal.signal(signal.SIGTERM, _handle_signal)
        signal.signal(signal.SIGINT, _handle_signal)

        self.hydrate()
        self.prune()
        last_prune = time.monotonic()

        while self._running:
            if time.monotonic() - last_prune >= t3_usage_slim.SECONDS_PER_DAY:
                try:
                    self.prune()
                except Exception as exc:
                    logger.error("Error during retention prune: %s", exc)
                last_prune = time.monotonic()
            try:
                self.sync()
            except Exception as exc:
                logger.error("Error during sync cycle: %s", exc)
            for _ in range(self.interval):
                if not self._running:
                    break
                time.sleep(1)

        self.sync()
        logger.info("T3 usage sync daemon stopped.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Synchronize T3 Code usage records.")
    parser.add_argument("--storage-dir", default=DEFAULT_STORAGE_DIR, type=Path)
    parser.add_argument("--userdata-dir", default=DEFAULT_USERDATA_DIR, type=Path)
    parser.add_argument("--home-dir", default=Path.home(), type=Path)
    parser.add_argument("--interval", default=DEFAULT_INTERVAL_SECS, type=int)
    parser.add_argument("action", nargs="?", choices=["hydrate", "sync", "daemon", "status", "compact"])
    parser.add_argument("--hydrate", action="store_true", help="Perform a one-time hydration")
    parser.add_argument("--sync", action="store_true", help="Perform a one-time sync")
    parser.add_argument("--daemon", action="store_true", help="Run sync loop as daemon")
    parser.add_argument("--status", action="store_true", help="Print persistent storage status")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="[%(asctime)s] [%(levelname)s] [t3-usage-sync] %(message)s")
    syncer = T3UsageSync(storage_dir=args.storage_dir, userdata_dir=args.userdata_dir, sync_interval=args.interval, home_dir=args.home_dir)

    action = args.action
    if args.status or action == "status":
        stat = syncer.status()
        print("T3 Usage Persistence Status:")
        print(f"  Storage Directory:       {stat['storage_dir']} (Mounted: {stat['storage_mounted']})")
        print(f"  Persisted Conversations: {stat['persisted_conversations']}")
        print(f"  Persisted Caches:        {stat['persisted_cache_files']}")
        print(f"  Live Conversations:      {stat['live_conversations']}")
        print(f"  Live Caches:             {stat['live_cache_files']}")
        print(f"  Layout:                  {stat.get('layout', 'none')}")
        print(f"  Deltas:                  {stat.get('deltas', 0)}")
        print(f"  OpenCode Files:          {stat.get('opencode_files', 0)}")
        return 0
    if action == "compact":
        print(f"Compacted {t3_usage_layout.compact(syncer.storage_cache)} deltas")
        return 0
    if args.hydrate or action == "hydrate":
        print(f"Hydrated: {syncer.hydrate()}")
        return 0
    if args.sync or action == "sync":
        print(f"Synced: {syncer.sync()}")
        return 0
    syncer.run_daemon()
    return 0


if __name__ == "__main__":
    sys.exit(main())
