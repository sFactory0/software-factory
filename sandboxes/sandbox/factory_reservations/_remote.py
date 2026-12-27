"""Reaches the standalone Factory Host reservation ledger and runs commands under a reservation (ADR 0188, ADR 0247).

A Factory Host process opens the ledger file directly. A factory-repository Development Sandbox, the operator
machine, or a Factory Host shell before the directory exists sends one JSON request over the strict host-key-checked
SSH path; the host runs the same stdlib-only ledger module against `/opt/factory-reservations`, creating the 0700
directory and 0600 SQLite file on first use.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
from typing import Callable, TypeVar

from sandbox._infra_helpers import build_ssh_cmd
from sandbox.config import parse_env_file, resolve_factory_root
from sandbox.host_key import HostKeyError
from ._guard import BLOCKED_EXIT_STATUS, held, is_blocked
from ._ledger import (
    DEFAULT_HOST_STATE_DIR,
    LEDGER_FILE,
    ReservationConflict,
    ReservationError,
    ReservationLedger,
    ReservationRefused,
    ReservationUnavailable,
)

HOST_STATE_ENV = "FACTORY_RESERVATION_HOST_STATE_DIR"
OPERATOR_TIMEOUT_SECONDS = 120
HOST_PYTHON_REQUIREMENT = "Python 3.10 or newer"
HOST_PYTHON_HELP = (
    "Factory Host needs Python 3.10 or newer for Factory Reservations. "
    "Install python3 (3.10+) on the Factory Host and retry."
)

T = TypeVar("T")


def _remote_script() -> str:
    """A stdlib-only host bootstrap that runs the same ledger module sent with the request."""
    return (
        "import json, sys, types\n"
        "raw = json.load(sys.stdin)\n"
        "pkg = types.ModuleType('factory_reservations_host')\n"
        "pkg.__path__ = []\n"
        "sys.modules['factory_reservations_host'] = pkg\n"
        "scopes = types.ModuleType('factory_reservations_host._scopes')\n"
        "scopes.__package__ = 'factory_reservations_host'\n"
        "sys.modules['factory_reservations_host._scopes'] = scopes\n"
        "exec(compile(raw['scopes'], '<scopes>', 'exec'), scopes.__dict__)\n"
        "ledger_mod = types.ModuleType('factory_reservations_host._ledger')\n"
        "ledger_mod.__package__ = 'factory_reservations_host'\n"
        "sys.modules['factory_reservations_host._ledger'] = ledger_mod\n"
        "exec(compile(raw['ledger'], '<ledger>', 'exec'), ledger_mod.__dict__)\n"
        "request = raw['request']\n"
        "try:\n"
        "    ledger = ledger_mod.ReservationLedger(raw['ledger_path'])\n"
        "    op = request.get('op')\n"
        "    result = getattr(ledger, op)(**{k: v for k, v in request.items() if k != 'op'})\n"
        "    payload = {'ok': True, 'result': result}\n"
        "except ledger_mod.ReservationError as exc:\n"
        "    payload = {'ok': False, 'code': exc.code, 'error': str(exc), 'holders': exc.holders}\n"
        "except (TypeError, ValueError) as exc:\n"
        "    payload = {'ok': False, 'code': 'invalid', 'error': str(exc)}\n"
        "print(json.dumps(payload, sort_keys=True, default=str))\n"
    )


def _remote_command() -> str:
    """The host shell command: check its Python version, then run the sent stdlib-only ledger sources."""
    message = shlex.quote(HOST_PYTHON_HELP)
    return (
        "if ! command -v python3 >/dev/null 2>&1; then "
        f"printf '%s\\n' {message} >&2; exit 127; fi; "
        "python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' || "
        f"{{ printf '%s\\n' {message} >&2; exit 127; }}; "
        "exec python3 -c " + shlex.quote(_remote_script())
    )


def _ledger_sources() -> tuple[str, str]:
    base = Path(__file__).resolve().parent
    return (base / "_scopes.py").read_text(encoding="utf-8"), (base / "_ledger.py").read_text(encoding="utf-8")


def _state_dir() -> Path:
    return Path(os.environ.get(HOST_STATE_ENV) or DEFAULT_HOST_STATE_DIR)


class RemoteLedger:
    """The ledger API of ReservationLedger, carried over SSH to the Factory Host."""

    def __init__(self, config, *, runner: Callable[..., subprocess.CompletedProcess] = subprocess.run):
        self._config = config
        self._runner = runner

    def acquire(self, *, scope: str, owner: str, purpose: str, ttl_seconds: int) -> dict:
        return self._call("acquire", scope=scope, owner=owner, purpose=purpose, ttl_seconds=ttl_seconds)

    def renew(self, *, reservation_id: str, token: str, ttl_seconds: int) -> dict:
        return self._call("renew", reservation_id=reservation_id, token=token, ttl_seconds=ttl_seconds)

    def release(self, *, reservation_id: str, token: str) -> dict:
        return self._call("release", reservation_id=reservation_id, token=token)

    def takeover(self, *, reservation_id: str, owner: str, purpose: str, ttl_seconds: int, confirmed: bool) -> dict:
        return self._call(
            "takeover", reservation_id=reservation_id, owner=owner, purpose=purpose,
            ttl_seconds=ttl_seconds, confirmed=confirmed,
        )

    def verify(self, *, reservation_id: str, token: str, scope: str) -> dict:
        return self._call("verify", reservation_id=reservation_id, token=token, scope=scope)

    def status(self, *, scope: str | None = None) -> list[dict]:
        return self._call("status", scope=scope)

    def check(self, *, scope: str) -> None:
        self._call("check", scope=scope)

    def _call(self, operation: str, **fields):
        scopes_source, ledger_source = _ledger_sources()
        body = {
            "scopes": scopes_source,
            "ledger": ledger_source,
            "ledger_path": str(_state_dir() / LEDGER_FILE),
            "request": {"op": operation, **fields},
        }
        request = json.dumps(body).encode("utf-8")
        try:
            command = build_ssh_cmd(self._config, _remote_command())
        except HostKeyError as exc:
            raise ReservationUnavailable(str(exc)) from exc
        try:
            completed = self._runner(
                command, input=request, capture_output=True, timeout=OPERATOR_TIMEOUT_SECONDS, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ReservationUnavailable(f"The Factory Host reservation ledger did not answer: {exc}") from exc
        payload = _last_json(completed.stdout)
        if payload is None:
            detail = (completed.stderr or b"").decode("utf-8", "replace").strip()[-400:]
            if completed.returncode == 127 or "Python 3.10" in detail:
                raise ReservationUnavailable(
                    f"{HOST_PYTHON_HELP} ({detail})" if detail else HOST_PYTHON_HELP
                )
            raise ReservationUnavailable(
                f"The Factory Host reservation ledger did not answer (exit {completed.returncode}). {detail}".rstrip()
            )
        if payload.get("ok"):
            return payload.get("result")
        error_class = _error_class(payload.get("code"))
        raise error_class(payload.get("error") or "Reservation request failed.", payload.get("holders"))


def _last_json(stdout: bytes | str | None) -> dict | None:
    text = stdout.decode("utf-8", "replace") if isinstance(stdout, bytes) else (stdout or "")
    for line in reversed(text.splitlines()):
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict) and "ok" in value:
            return value
    return None


def _error_class(code: str | None) -> type[ReservationError]:
    return {
        "conflict": ReservationConflict,
        "refused": ReservationRefused,
        "unavailable": ReservationUnavailable,
    }.get(code or "", ReservationError)


def host_config(dotenv: dict[str, str] | None = None):
    """The Factory Host SSH settings from the factory-root .env or the saved Factory Host connection."""
    from sandbox.infra_deploy import resolve_vps_ssh_config

    if dotenv is None:
        root = resolve_factory_root()
        dotenv = parse_env_file(root / ".env") if (root / ".env").is_file() else {}
    try:
        return resolve_vps_ssh_config(remote_dir=DEFAULT_HOST_STATE_DIR, dotenv=dotenv)
    except (ValueError, FileNotFoundError) as exc:
        raise ReservationUnavailable(f"Cannot reach the Factory Host to read reservations: {exc}") from exc


def _on_factory_host() -> bool:
    return os.environ.get("FACTORY_BACKEND_LOCAL") == "1" or os.environ.get("FACTORY_LOCAL_FACTORY") == "1"


def resolve_transport(config=None):
    """The ledger this process should use: the local file on the Factory Host, otherwise SSH to it."""
    state_dir = _state_dir()
    if state_dir.is_dir() or _on_factory_host():
        return ReservationLedger(state_dir / LEDGER_FILE)
    return RemoteLedger(config if config is not None else host_config())


def reserve_scope(scope: str, purpose: str, *, config=None):
    """Context manager that holds `scope` for the length of a command. Raises ReservationError when refused."""
    return held(resolve_transport(config), scope=scope, purpose=purpose)


def run_reserved(
    scope: str | None, purpose: str, call: Callable[[], T], *, config=None,
) -> T | int:
    """Runs `call` under `scope`; a refused or unreachable reservation prints the reason and returns an exit status.

    A `scope` of None means the work changes no factory or shared host, so it runs without a reservation.
    """
    if scope is None:
        return call()
    try:
        with reserve_scope(scope, purpose, config=config):
            return call()
    except ReservationError as exc:
        return report_refusal(exc)


def report_refusal(exc: ReservationError) -> int:
    """Prints why a command could not run under its reservation and returns the command's exit status."""
    print(f"❌ {exc}", file=sys.stderr)
    return BLOCKED_EXIT_STATUS if is_blocked(exc) else 1
