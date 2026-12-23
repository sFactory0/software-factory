"""``modal-sandbox agent-session``: start and end Agent Workflows through the Factory Host (ADR 0232)."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import urllib.parse

from sandbox import host_ssh
from sandbox.config import parse_env_file, resolve_factory_root

DEFAULT_HOST_DIR = "/opt/sandbox-dashboard"
DEFAULT_SERVICE = "factory-backend"
DEFAULT_COMPOSE_FILE = "docker-compose.stack.yml"


def _iso(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="modal-sandbox agent-session",
        description=(
            "Start or end an Agent Workflow so the shared browser can test the Factory Dashboard without "
            "the Basic Auth password. Sessions last 30 minutes, renew within the workflow deadline (at most "
            "8 hours), and are revoked by end."
        ),
    )
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("start", help="Start a workflow and print its one-time browser login URL.")
    start.add_argument(
        "--ttl-seconds", type=int, default=8 * 60 * 60,
        help="Workflow deadline in seconds, clamped to at most 8 hours (default: 28800).",
    )
    start.add_argument(
        "--session-ttl-seconds", type=int, default=30 * 60,
        help="Session lifetime in seconds, clamped to at most 30 minutes (default: 1800).",
    )
    start.add_argument("--label", default="", help="Optional short workflow label; never a secret.")
    start.add_argument("--local", action="store_true", help="Operate this host's store directly.")
    end = commands.add_parser("end", help="Revoke a workflow and every session it created.")
    end.add_argument("workflow_id", help="Workflow ID printed by start.")
    end.add_argument("--local", action="store_true", help="Operate this host's store directly.")
    return parser


def _dashboard_origin(env: dict[str, str] | None = None) -> str:
    values = os.environ if env is None else env
    explicit = (values.get("FACTORY_PUBLIC_URL") or "").strip().rstrip("/")
    if explicit:
        candidate = explicit
    else:
        base = (values.get("APPS_BASE_DOMAIN") or "").strip().strip(".").lower()
        if not base:
            raise ValueError(
                "APPS_BASE_DOMAIN or FACTORY_PUBLIC_URL is required to build the Agent Session login URL."
            )
        candidate = f"https://{base}"
    parsed = urllib.parse.urlsplit(candidate)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("The Factory Dashboard URL is not a valid HTTP(S) origin.")
    if (parsed.path and parsed.path != "/") or parsed.query or parsed.fragment:
        raise ValueError("The Factory Dashboard URL must be an origin without a path, query, or fragment.")
    return f"{parsed.scheme}://{parsed.netloc}"


def _local_mode(args: argparse.Namespace) -> bool:
    return bool(args.local or os.environ.get("FACTORY_BACKEND_LOCAL") == "1")


def _start_local(args: argparse.Namespace) -> dict:
    from ._store import default_agent_session_store

    started = default_agent_session_store().start(
        label=args.label,
        ttl_seconds=args.ttl_seconds,
        session_ttl_seconds=args.session_ttl_seconds,
    )
    origin = _dashboard_origin()
    code = urllib.parse.quote(started.code, safe="")
    return {
        "workflow_id": started.workflow_id,
        "login_url": f"{origin}/api/agent-session/login?code={code}",
        "bootstrap_expires_at": _iso(started.bootstrap_expires_at),
        "session_ttl_seconds": started.session_ttl_seconds,
        "workflow_deadline": _iso(started.workflow_deadline),
    }


def _end_local(args: argparse.Namespace) -> dict:
    from ._store import default_agent_session_store

    ended = default_agent_session_store().end(args.workflow_id)
    return {
        "workflow_id": ended.workflow_id,
        "found": ended.found,
        "revoked_sessions": ended.revoked_sessions,
    }


def _remote_command(arguments: list[str]) -> str:
    host_dir = (os.environ.get("FACTORY_HOST_DASHBOARD_DIR") or DEFAULT_HOST_DIR).strip()
    service = (os.environ.get("FACTORY_HOST_BACKEND_SERVICE") or DEFAULT_SERVICE).strip()
    compose_file = (os.environ.get("FACTORY_HOST_COMPOSE_FILE") or DEFAULT_COMPOSE_FILE).strip()
    inner = ["python", "-m", "sandbox.agent_sessions._cli", *arguments, "--local"]
    quoted = " ".join(shlex.quote(part) for part in inner)
    return (
        f"cd {shlex.quote(host_dir)} && "
        f"docker compose -f {shlex.quote(compose_file)} exec -T {shlex.quote(service)} {quoted}"
    )


def _run_remote(arguments: list[str]) -> dict:
    from sandbox.host_key import explain_ssh_failure
    from sandbox.infra_deploy import build_ssh_cmd, resolve_vps_ssh_config

    root = resolve_factory_root()
    dotenv = parse_env_file(root / ".env") if (root / ".env").is_file() else {}
    config = resolve_vps_ssh_config(dotenv=dotenv)
    command = _remote_command(arguments)
    try:
        result = subprocess.run(
            build_ssh_cmd(config, command),
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError("The Factory Host did not answer within 30s.") from None
    if result.returncode != 0:
        explanation = explain_ssh_failure(result.stderr or "", config.host, config.port)
        if explanation:
            raise RuntimeError(explanation)
        detail = next((line.strip() for line in (result.stderr or "").splitlines() if line.strip()), "")
        raise RuntimeError(detail[:300] or "The Factory Host refused the Agent Session command.")
    try:
        payload = json.loads((result.stdout or "").strip())
    except ValueError:
        raise RuntimeError("The Factory Host returned an unexpected Agent Session response.") from None
    if not isinstance(payload, dict):
        raise RuntimeError("The Factory Host returned an unexpected Agent Session response.")
    return payload


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "start":
            local_args = [
                "start",
                "--ttl-seconds", str(args.ttl_seconds),
                "--session-ttl-seconds", str(args.session_ttl_seconds),
                "--label", args.label,
            ]
            result = _start_local(args) if _local_mode(args) else _run_remote(local_args)
        else:
            local_args = ["end", args.workflow_id]
            result = _end_local(args) if _local_mode(args) else _run_remote(local_args)
    except Exception as exc:  # noqa: BLE001 - host and configuration errors are fixed-text diagnostics
        print(f"Agent Session command failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
