"""Stdlib-only Factory Host worker for `modal-sandbox sandbox-ssh` remote dispatch.

The Admin Sandbox feeds this script over stdin through its strict Factory Host SSH connection; the
payload arrives as base64 JSON in ``FACTORY_SSH_PAYLOAD``. Private key material stays on the host.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import shlex
import sqlite3
import subprocess
import sys
import tempfile


def _records(db_path: Path) -> tuple[str | None, str | None]:
    if not db_path.is_file():
        return None, None
    try:
        connection = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    except sqlite3.Error:
        return None, None
    try:
        rows = connection.execute(
            "SELECT name, data_json FROM singletons WHERE name IN (?, ?)",
            ("host_credentials", "host_settings"),
        ).fetchall()
    except sqlite3.Error:
        return None, None
    finally:
        connection.close()
    by_name = {name: data for name, data in rows}

    def value(record_name: str, key: str) -> str | None:
        raw = by_name.get(record_name)
        if not raw:
            return None
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            return None
        entries = data.get("entries") if isinstance(data, dict) else None
        entry = entries.get(key) if isinstance(entries, dict) else None
        value = entry.get("value") if isinstance(entry, dict) else None
        return value if isinstance(value, str) and value else None

    return value("host_credentials", "sandbox_ssh_private_key"), value("host_settings", "ssh_public_key")


def _fingerprint(public_key: str) -> str | None:
    parts = public_key.strip().split()
    if len(parts) < 2:
        return None
    try:
        blob = base64.b64decode(parts[1], validate=True)
    except ValueError:
        return None
    digest = hashlib.sha256(blob).digest()
    return "SHA256:" + base64.b64encode(digest).decode("ascii").rstrip("=")


def _public_from_private(private_key: str) -> str | None:
    with tempfile.NamedTemporaryFile("w", delete=False) as handle:
        handle.write(private_key)
        path = Path(handle.name)
    try:
        os.chmod(path, 0o600)
        result = subprocess.run(
            ["ssh-keygen", "-y", "-f", str(path)],
            capture_output=True, text=True, timeout=15, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    finally:
        path.unlink(missing_ok=True)
    if result.returncode != 0 or not result.stdout.strip():
        return None
    return result.stdout.strip()


def status_for_db(db_path: Path) -> dict:
    private_key, public_key = _records(db_path)
    if private_key:
        derived = _public_from_private(private_key)
        if derived:
            return {"state": "managed", "public_key": derived, "fingerprint": _fingerprint(derived)}
        return {"state": "missing", "public_key": None, "fingerprint": None}
    if public_key:
        return {"state": "legacy", "public_key": public_key, "fingerprint": _fingerprint(public_key)}
    return {"state": "missing", "public_key": None, "fingerprint": None}


def run_exec(payload: dict) -> int:
    db_path = Path(str(payload.get("db_path") or ""))
    private_key, _ = _records(db_path)
    if not private_key:
        print("No generated sandbox SSH key is stored on this Factory Host.", file=sys.stderr)
        return 1
    with tempfile.NamedTemporaryFile("w", prefix="factory-sandbox-key-", suffix=".tmp", delete=False) as handle:
        handle.write(private_key)
        key_path = Path(handle.name)
    try:
        os.chmod(key_path, 0o600)
        command = [str(part) for part in payload.get("command") or []]
        argv = [
            "ssh",
            "-i", str(key_path),
            "-o", "IdentitiesOnly=yes",
            "-o", "BatchMode=yes",
            "-o", "StrictHostKeyChecking=no",
            "-o", "UserKnownHostsFile=/dev/null",
            "-p", str(payload["port"]),
            f"{payload.get('user', 'root')}@{payload['host']}",
            shlex.join(command),
        ]
        result = subprocess.run(
            argv, capture_output=True, text=True,
            timeout=int(payload.get("timeout") or 120), check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"SSH command failed: {type(exc).__name__}", file=sys.stderr)
        return 1
    finally:
        key_path.unlink(missing_ok=True)
    if result.stdout:
        sys.stdout.write(result.stdout)
    if result.stderr:
        sys.stderr.write(result.stderr)
    return result.returncode


def main() -> int:
    try:
        payload = json.loads(base64.b64decode(os.environ["FACTORY_SSH_PAYLOAD"]).decode("utf-8"))
    except (KeyError, ValueError, UnicodeError):
        print("Invalid sandbox SSH helper payload.", file=sys.stderr)
        return 2
    action = payload.get("action")
    db_path = Path(str(payload.get("db_path") or ""))
    if action == "check":
        status = status_for_db(db_path)
        print(json.dumps(status, sort_keys=True))
        if status["state"] == "managed":
            return 0
        if status["state"] == "missing" and payload.get("allow_missing"):
            return 0
        return 1
    if action == "exec":
        return run_exec(payload)
    print(f"Unknown sandbox SSH helper action: {action!r}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
