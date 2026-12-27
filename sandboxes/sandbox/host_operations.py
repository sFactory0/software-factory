"""Run a Factory Host Vercel operation locally or in the installed host service over strict SSH (ADR 0248).

A Factory Host process runs the operation in-process. A factory-repository Development Sandbox sends one JSON
request over the strict host-key-checked SSH path; the host executes the same module in the installed host-service
release (`<root>/<role>/current/.venv` with `<root>/<role>/current/.env`) through `sandbox.host_service._runtime`,
which already holds the active data directory's `factory.db`, the shared Vercel connection, and the host environment.
No host credential is copied into the sandbox; a container-only host refuses with the host-service install message.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any, Callable, Mapping

from sandbox.host_service import installed_module_command

OPERATION_TIMEOUT_SECONDS = 1200
SERVE_COMMAND = "serve"


def _runtime_env() -> dict[str, str]:
    from sandbox.config import parse_env_file, resolve_factory_root

    root = resolve_factory_root()
    dotenv = parse_env_file(root / ".env") if (root / ".env").is_file() else {}
    return {**dotenv, **os.environ}


def _local_mode(environ: Mapping[str, str] | None = None) -> bool:
    """True when this process can reach the Factory Host state and Vercel connection directly."""
    env = os.environ if environ is None else environ
    if env.get("FACTORY_BACKEND_LOCAL") == "1" or env.get("FACTORY_LOCAL_FACTORY") == "1":
        return True
    try:
        from sandbox.apps._sqlite import resolve_cli_db_path

        return resolve_cli_db_path().is_file()
    except Exception:  # noqa: BLE001 - no local host state database configured
        return False


def _local_execute(operation: str, payload: Mapping[str, Any]) -> dict[str, Any]:
    if operation == "dashboards":
        from sandbox.dashboards_vercel_cli import execute_local

        return execute_local(dict(payload))
    if operation == "docs":
        from sandbox.docs_deploy import _execute_local

        return _execute_local(dict(payload))
    raise ValueError(f"Unknown Factory Host operation: {operation}")


def _remote_command(operation: str, environ: Mapping[str, str] | None = None) -> str:
    return installed_module_command(
        "sandbox.host_operations",
        [SERVE_COMMAND, operation],
        environ=environ,
    )


def _resolve_config():
    from sandbox.config import parse_env_file, resolve_factory_root
    from sandbox.infra_deploy import resolve_vps_ssh_config

    root = resolve_factory_root()
    dotenv = parse_env_file(root / ".env") if (root / ".env").is_file() else {}
    return resolve_vps_ssh_config(dotenv=dotenv)


def _last_json(stdout: bytes | str | None) -> dict[str, Any] | None:
    text = stdout.decode("utf-8", "replace") if isinstance(stdout, bytes) else (stdout or "")
    for line in reversed(text.splitlines()):
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict) and "ok" in value:
            return value
    return None


def run_host_operation(
    operation: str,
    payload: Mapping[str, Any],
    *,
    local_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    config=None,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
    environ: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Run one operation locally on the Factory Host or in the installed host-service release through strict SSH (ADR 0248)."""
    if _local_mode(environ):
        return (local_fn or (lambda body: _local_execute(operation, body)))(dict(payload))
    from sandbox.host_key import HostKeyError

    try:
        ssh_config = config or _resolve_config()
        env = _runtime_env() if environ is None else environ
        command = _build_ssh(ssh_config, _remote_command(operation, environ=env))
    except HostKeyError as exc:
        raise RuntimeError(str(exc)) from None
    request = json.dumps({"operation": operation, "payload": dict(payload)}).encode("utf-8")
    try:
        completed = runner(
            command, input=request, capture_output=True, timeout=OPERATION_TIMEOUT_SECONDS, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"The Factory Host operation did not answer: {exc}") from None
    answer = _last_json(completed.stdout)
    if answer is None:
        detail = (completed.stderr or b"").decode("utf-8", "replace").strip()[-400:] if isinstance(completed.stderr, bytes) else str(completed.stderr or "")[-400:]
        raise RuntimeError(
            f"The Factory Host operation did not answer (exit {completed.returncode}). {detail}".rstrip()
        )
    if not answer.get("ok"):
        raise RuntimeError(str(answer.get("error") or "Factory Host operation failed."))
    return answer.get("result")


def _build_ssh(config, script: str) -> list[str]:
    from sandbox.infra_deploy import build_ssh_cmd

    return build_ssh_cmd(config, script)


def serve(
    operation: str,
    stdin: Any = None,
    stdout: Any = None,
) -> int:
    """Read one JSON request and answer one JSON line; never print a credential."""
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    try:
        request = json.loads(stdin.read() or "{}")
        if not isinstance(request, dict):
            raise ValueError("The Factory Host request must be a JSON object.")
        payload = request.get("payload") if isinstance(request.get("payload"), dict) else {}
        result = _local_execute(operation, payload)
        answer = {"ok": True, "result": result}
    except Exception as exc:  # noqa: BLE001 - return one safe failure line
        answer = {"ok": False, "error": str(exc).strip() or type(exc).__name__}
    print(json.dumps(answer, sort_keys=True), file=stdout, flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sandbox.host_operations")
    commands = parser.add_subparsers(dest="command", required=True)
    serve_parser = commands.add_parser(SERVE_COMMAND)
    serve_parser.add_argument("operation", choices=("dashboards", "docs"))
    args = parser.parse_args(argv)
    return serve(args.operation)


if __name__ == "__main__":
    raise SystemExit(main())
