"""Run isolated T3 Code usage queries against scratch copies of host data."""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import tempfile
import time
from typing import Any
from urllib.error import URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

T3_BINARY = Path("/opt/t3/t3")
_SCAN_ENV = (
    "ANTIGRAVITY_DATA_DIR", "OPENCODE_DATA_DIR", "CLAUDE_CONFIG_DIR", "CODEX_HOME",
    "T3CODE_HOME", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "T3CODE_HOST_ID", "T3_PORT", "T3_PUBLIC_URL",
)
_TOKEN_FIELDS = (
    "uncachedInputTokens", "cachedInputTokens", "cacheCreationTokens",
    "outputTokens", "reasoningTokens",
)
# Variables a throwaway T3 reader may keep when it runs inside the Factory Backend,
# whose environment also holds dashboard and GitHub credentials.
_SAFE_ENV = (
    "PATH", "LANG", "LC_ALL", "TMPDIR", "TZ", "SSL_CERT_FILE", "SSL_CERT_DIR",
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy",
)


def _port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _http_json(url: str, *, token: str | None = None, body: dict | None = None) -> dict:
    headers = {"Accept": "application/json"}
    data = None
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode()
    with urlopen(Request(url, data=data, headers=headers), timeout=10) as response:
        if response.status != 200:
            raise RuntimeError(f"T3 endpoint returned HTTP {response.status}")
        return json.loads(response.read())


def _recv_exact(sock: socket.socket, length: int, buffered: bytearray) -> bytes:
    while len(buffered) < length:
        chunk = sock.recv(max(4096, length - len(buffered)))
        if not chunk:
            raise ConnectionError("T3 WebSocket closed unexpectedly")
        buffered.extend(chunk)
    out = bytes(buffered[:length])
    del buffered[:length]
    return out


def _ws_frame(sock: socket.socket, payload: bytes, opcode: int = 1) -> None:
    mask = os.urandom(4)
    size = len(payload)
    header = bytes([0x80 | opcode])
    if size < 126:
        header += bytes([0x80 | size])
    elif size < 65536:
        header += bytes([0x80 | 126]) + struct.pack("!H", size)
    else:
        header += bytes([0x80 | 127]) + struct.pack("!Q", size)
    sock.sendall(header + mask + bytes(value ^ mask[i % 4] for i, value in enumerate(payload)))


def _ws_read(sock: socket.socket, buffered: bytearray) -> tuple[bool, int, bytes]:
    first, second = _recv_exact(sock, 2, buffered)
    fin, opcode, size = bool(first & 0x80), first & 0x0F, second & 0x7F
    if size == 126:
        size = struct.unpack("!H", _recv_exact(sock, 2, buffered))[0]
    elif size == 127:
        size = struct.unpack("!Q", _recv_exact(sock, 8, buffered))[0]
    mask = _recv_exact(sock, 4, buffered) if second & 0x80 else b""
    payload = _recv_exact(sock, size, buffered)
    if mask:
        payload = bytes(value ^ mask[i % 4] for i, value in enumerate(payload))
    return fin, opcode, payload


def _rpc(port: int, ticket: str, *, time_zone: str = "UTC") -> dict[str, Any]:
    key = base64.b64encode(os.urandom(16)).decode()
    sock = socket.create_connection(("127.0.0.1", port), timeout=10)
    sock.settimeout(30)
    path = f"/ws?orchestrationProtocol=2&wsTicket={quote(ticket, safe='')}"
    request = (
        f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\n"
        f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
        "Sec-WebSocket-Version: 13\r\n\r\n"
    )
    sock.sendall(request.encode())
    response = bytearray()
    while b"\r\n\r\n" not in response:
        chunk = sock.recv(4096)
        if not chunk:
            raise ConnectionError("T3 closed connection during WebSocket upgrade")
        response.extend(chunk)
    header_end = response.index(b"\r\n\r\n")
    if not response.startswith(b"HTTP/1.1 101"):
        raise RuntimeError(f"T3 WebSocket upgrade failed: {response.splitlines()[0].decode(errors='replace')}")
    buffered = bytearray(response[header_end + 4:])
    _ws_frame(sock, json.dumps({
        "_tag": "Request", "id": "1", "tag": "server.getUsageSummary",
        "payload": {"sinceDay": "2020-01-01", "untilDay": "2099-12-31", "timeZone": time_zone, "awaitRefresh": True},
        "headers": [],
    }).encode())
    try:
        message_buf = bytearray()
        while True:
            fin, opcode, payload = _ws_read(sock, buffered)
            if opcode == 8:
                raise RuntimeError("T3 closed the WebSocket before returning usage")
            if opcode == 9:
                _ws_frame(sock, payload, 10)
                continue
            if opcode == 10:
                continue
            if opcode in (1, 2):
                message_buf = bytearray(payload)
            elif opcode == 0:
                message_buf.extend(payload)
            else:
                continue
            if not fin:
                continue
            value = json.loads(message_buf)
            message_buf.clear()
            frames = value if isinstance(value, list) else [value]
            for frame in frames:
                if frame.get("_tag") == "Exit" and str(frame.get("requestId")) == "1":
                    if frame.get("exit", {}).get("_tag") != "Success":
                        raise RuntimeError(f"T3 usage RPC failed: {frame.get('exit')}")
                    return frame["exit"]["value"]
    finally:
        sock.close()


def _remap_cache_paths(path: Path, replacements: dict[str, str]) -> None:
    """Rewrite cache path prefixes when moving cached data into or out of scratch."""
    if not replacements:
        return
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return

    def remap(target: str) -> str:
        for source, destination in replacements.items():
            if target == source or target.startswith(source + "/"):
                return destination + target[len(source):]
        return target

    files = value.get("files")
    if isinstance(files, dict):
        value["files"] = {remap(key): entry for key, entry in files.items()}
    sources = value.get("sources")
    if isinstance(sources, dict):
        for source in sources.values():
            if isinstance(source, dict) and isinstance(source.get("dir"), str):
                source["dir"] = remap(source["dir"])
    covered = value.get("coveredSince")
    if isinstance(covered, dict):
        value["coveredSince"] = {
            key.split("\0", 1)[0] + "\0" + remap(key.split("\0", 1)[1])
            if "\0" in key else key: item for key, item in covered.items()
        }
    path.write_text(json.dumps(value, separators=(",", ":")), encoding="utf-8")


def _usage_settings() -> dict[str, Any]:
    """T3 Code settings that grant usage access to every Factory Provider's driver."""
    from sandbox.providers import with_automation

    return {
        "providerInstances": {
            row.automation.driver: {
                "driver": row.automation.driver,
                "enabled": True,
                "usageAccess": "allowed",
            }
            for row in with_automation()
        }
    }


def usage_totals(
    cache_source: Path | None = None,
    transcript_sources: dict[str, Path] | None = None,
    provider_roots: dict[str, tuple[str, str]] | None = None,
    env_overrides: dict[str, str] | None = None,
    include_scan_paths: bool = False,
    remove_transcripts_after_query: bool = False,
    export_cache_dir: Path | None = None,
    time_zone: str = "UTC",
    minimal_env: bool = False,
) -> dict[str, Any]:
    """Start throwaway T3, copy data into a private HOME, and query usage totals."""
    if not T3_BINARY.is_file():
        raise FileNotFoundError(T3_BINARY)
    with tempfile.TemporaryDirectory(prefix="t3-usage-verify-", ignore_cleanup_errors=True) as temporary:
        root = Path(temporary)
        home, base = root / "home", root / "base"
        home.mkdir()
        env = (
            {key: value for key, value in os.environ.items() if key in _SAFE_ENV}
            if minimal_env
            else os.environ.copy()
        )
        for name in _SCAN_ENV:
            env.pop(name, None)
        roots = provider_roots or {}
        env.update({"HOME": str(home), "T3CODE_HOME": str(base)})
        for env_name, relative in roots.values():
            env[env_name] = str(home / relative)
        env.update(
            {key: value.replace("${HOME}", str(home)) for key, value in (env_overrides or {}).items()}
        )
        userdata = base / "userdata"
        userdata.mkdir(parents=True, exist_ok=True)
        # T3 Code scans a provider only once its instance has usageAccess, so grant every Provider's driver.
        (userdata / "settings.json").write_text(json.dumps(_usage_settings()), encoding="utf-8")
        if cache_source and cache_source.is_dir():
            destination = userdata
            for item in cache_source.iterdir():
                if not item.is_file():
                    continue
                if item.name.startswith("usage-scan-cache-"):
                    target = destination / item.name
                    shutil.copy2(item, target)
                    _remap_cache_paths(
                        target, {source: str(home / relative) for source, (_, relative) in roots.items()}
                    )
                elif item.name == "usage-model-rates.json":
                    shutil.copy2(item, destination / item.name)
        for relative, source in (transcript_sources or {}).items():
            if source.exists():
                target = home / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                if source.is_dir():
                    shutil.copytree(source, target, dirs_exist_ok=True)
                else:
                    shutil.copy2(source, target)
        port = _port()
        process = subprocess.Popen(
            [
                str(T3_BINARY), "serve", "--base-dir", str(base), "--host", "127.0.0.1",
                "--port", str(port), "--no-browser",
            ],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            url = f"http://127.0.0.1:{port}"
            for _ in range(120):
                if process.poll() is not None:
                    raise RuntimeError(f"T3 exited with status {process.returncode}")
                try:
                    _http_json(f"{url}/api/auth/session")
                    break
                except (URLError, ValueError):
                    time.sleep(0.25)
            else:
                raise TimeoutError("T3 session endpoint did not become ready")
            token = subprocess.check_output(
                [
                    str(T3_BINARY), "auth", "session", "issue", "--base-dir", str(base),
                    "--ttl", "1h", "--token-only",
                ],
                env=env,
                text=True,
                timeout=10,
            ).strip()
            ticket_url = f"{url}/api/auth/websocket-ticket/rpc"
            ticket = _http_json(ticket_url, token=token, body={})["ticket"]
            result = _rpc(port, ticket, time_zone=time_zone)
            totals = _totals(result)
            without_transcripts = None
            codex_evidence = None
            if remove_transcripts_after_query and transcript_sources:
                for relative in transcript_sources:
                    shutil.rmtree(home / relative, ignore_errors=True)
                ticket = _http_json(ticket_url, token=token, body={})["ticket"]
                without_transcripts = _totals(_rpc(port, ticket, time_zone=time_zone))
                # T3 Code writes its scan cache when it stops, so stop it before reading the cache evidence.
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
                codex_prefix = str(home / ".codex-profile/sessions") + "/"
                codex_entries = [
                    key for cached in (base / "userdata").glob("usage-scan-cache-*.json")
                    for key in _load_cache(cached).get("files", {})
                    if key.startswith(codex_prefix)
                ]
                codex_evidence = {
                    "profileCacheEntries": len(codex_entries),
                    "entriesWithoutTranscripts": sum(not Path(key).is_file() for key in codex_entries),
                }
            if include_scan_paths:
                totals["scanSources"] = [
                    {
                        "provider": source.get("fingerprint", {}).get("provider"),
                        "path": source.get("fingerprint", {}).get("resolvedHomePath"),
                        "status": source.get("status"),
                        "scannedFiles": source.get("scannedFiles"),
                        "directoryExists": Path(
                            source.get("fingerprint", {}).get("resolvedHomePath", "")
                        ).is_dir(),
                    }
                    for source in result.get("sources", [])
                    if isinstance(source, dict) and isinstance(source.get("fingerprint"), dict)
                ]
            if without_transcripts is not None:
                return {
                    "withTranscripts": totals,
                    "withoutTranscripts": without_transcripts,
                    "codexCache": codex_evidence,
                }
            return totals
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
            if export_cache_dir is not None and (base / "userdata").is_dir():
                export_cache_dir.mkdir(parents=True, exist_ok=True)
                reverse = {str(home / relative): source for source, (_, relative) in roots.items()}
                for item in (base / "userdata").glob("usage-scan-cache-*.json"):
                    target = export_cache_dir / item.name
                    shutil.copy2(item, target)
                    _remap_cache_paths(target, reverse)


def _load_cache(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def provider_model_day_totals(summary: dict[str, Any]) -> dict[tuple[str, str, str], dict[str, Any]]:
    """Aggregate usage buckets by (provider, model, day), independent of sourcePath."""
    grouped: dict[tuple[str, str, str], dict[str, Any]] = {}
    for bucket in summary.get("buckets", []):
        key = (str(bucket.get("provider", "")), str(bucket.get("model", "")), str(bucket.get("day", "")))
        entry = grouped.setdefault(
            key,
            {"totals": {field: 0 for field in _TOKEN_FIELDS}, "costUsd": 0.0, "records": 0},
        )
        raw_totals = bucket.get("totals", {})
        for field in _TOKEN_FIELDS:
            entry["totals"][field] += int(raw_totals.get(field, 0) or 0)
        entry["costUsd"] = round(entry["costUsd"] + float(bucket.get("costUsd", 0.0) or 0.0), 9)
        entry["records"] += int(bucket.get("records", 0) or 0)
    return dict(sorted(grouped.items()))


def _totals(summary: dict[str, Any]) -> dict[str, Any]:
    """Keep per-(provider, model, day) totals and raw buckets without host-specific scan noise."""
    return {
        "buckets": summary.get("buckets", []),
        "byProviderModelDay": [
            {"provider": p, "model": m, "day": d, **values}
            for (p, m, d), values in provider_model_day_totals(summary).items()
        ],
    }
