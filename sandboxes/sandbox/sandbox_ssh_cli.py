"""Factory Host helper that authenticates to a launched sandbox with the stored host-managed SSH key."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

from sandbox.apps._sqlite import resolve_cli_db_path
from sandbox.apps._store import FactoryStateStore
from sandbox.host_config import HostConfig
from sandbox.host_config import _sandbox_ssh_key as key_state

DEFAULT_TIMEOUT_SECONDS = 120


def _store_config() -> HostConfig:
    return HostConfig(store=FactoryStateStore(db_path=resolve_cli_db_path()))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="modal-sandbox sandbox-ssh",
        description=(
            "Run SSH commands inside a launched sandbox from the Factory Host using the stored "
            "host-managed sandbox SSH key. The key is materialized only as a temporary 0600 file for one command."
        ),
    )
    parser.add_argument("--check", action="store_true", help="Report whether a generated key is stored; never prints private key material.")
    parser.add_argument("--allow-missing", action="store_true", help="With --check, accept a missing key (a deployment generates it on startup).")
    parser.add_argument("--host", help="Launched sandbox SSH host, as shown in its launch response.")
    parser.add_argument("--port", type=int, help="Launched sandbox SSH port, as shown in its launch response.")
    parser.add_argument("--user", default="root", help="SSH user (default: root).")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_SECONDS, help=f"SSH command timeout in seconds (default: {DEFAULT_TIMEOUT_SECONDS}).")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="Remote command after --.")
    return parser


def run_sandbox_ssh(
    host: str,
    port: int,
    command: list[str],
    *,
    user: str = "root",
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
    config: HostConfig | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run one SSH command with the stored key materialized temporarily and removed afterwards."""
    config = config or _store_config()
    private_key = key_state.stored_sandbox_ssh_private_key(config)
    if not private_key:
        raise RuntimeError(
            "No generated sandbox SSH key is stored on this Factory Host. Open Factory Settings → Host Defaults "
            "and rotate the sandbox SSH key."
        )
    remote = shlex.join(command) if command else None
    with tempfile.NamedTemporaryFile("w", prefix="factory-sandbox-key-", suffix=".tmp", delete=False) as handle:
        handle.write(private_key)
        key_path = Path(handle.name)
    try:
        os.chmod(key_path, 0o600)
        argv = [
            "ssh",
            "-i", str(key_path),
            "-o", "IdentitiesOnly=yes",
            "-o", "BatchMode=yes",
            "-o", "StrictHostKeyChecking=no",
            "-o", "UserKnownHostsFile=/dev/null",
            "-p", str(port),
            f"{user}@{host}",
        ]
        if remote is not None:
            argv.append(remote)
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)
    finally:
        key_path.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.allow_missing and not args.check:
        parser.error("--allow-missing requires --check.")
    try:
        config = _store_config()
    except Exception as exc:  # noqa: BLE001 - fixed text only; no value is involved
        print(f"❌ {exc}", file=sys.stderr)
        return 1
    if args.check:
        status = key_state.sandbox_ssh_key_status(config)
        state = status["state"]
        print(json.dumps(status, sort_keys=True))
        if state == "managed":
            return 0
        if state == "missing" and args.allow_missing:
            return 0
        return 1
    if not args.host or args.port is None:
        parser.error("--host and --port are required unless --check is given.")
    if args.port <= 0 or args.port > 65535:
        parser.error("--port must be between 1 and 65535.")
    command = list(args.command)
    if command[:1] == ["--"]:
        command = command[1:]
    if not command:
        parser.error("Provide a remote command after --.")
    try:
        result = run_sandbox_ssh(
            args.host, args.port, command, user=args.user, timeout=args.timeout, config=config
        )
    except (RuntimeError, subprocess.TimeoutExpired) as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 1
    if result.stdout:
        sys.stdout.write(result.stdout)
    if result.stderr:
        sys.stderr.write(result.stderr)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
