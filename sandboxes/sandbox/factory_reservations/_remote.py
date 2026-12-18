"""Reaches the Factory Host reservation ledger and runs commands under a reservation (ADR 0188).

A factory-repository Development Sandbox or the Factory Host reaches the ledger over SSH by running the operator inside the Deployment
Backend worker image. A process on the Factory Host itself opens the ledger file directly.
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
    LEDGER_FILE,
    ReservationConflict,
    ReservationError,
    ReservationLedger,
    ReservationNotInstalled,
    ReservationRefused,
    ReservationUnavailable,
)

DEPLOYMENT_BACKEND_DIR = "/opt/deployment-backend"
HOST_STATE_ENV = "FACTORY_RESERVATION_HOST_STATE_DIR"
DEFAULT_HOST_STATE_DIR = f"{DEPLOYMENT_BACKEND_DIR}/.data/state"
OPERATOR_TIMEOUT_SECONDS = 120
NOT_INSTALLED_EXIT_STATUS = 44

T = TypeVar("T")


def operator_command() -> str:
    """The one-shot worker command, sharing the Deployment Backend's state volume at /state.

    Without the Deployment Backend's compose file there is no ledger yet, so the command exits with
    NOT_INSTALLED_EXIT_STATUS rather than failing for an unrelated reason.
    """
    compose = f"{DEPLOYMENT_BACKEND_DIR}/compose.yml"
    env_file = f"{DEPLOYMENT_BACKEND_DIR}/.env"
    missing = f"{{ echo 'Deployment Backend is not installed' >&2; exit {NOT_INSTALLED_EXIT_STATUS}; }}"
    ledger = Path(DEFAULT_HOST_STATE_DIR) / LEDGER_FILE
    # A backend installed before Factory Reservations lacks the operator module. Treat it like a host without a
    # ledger, so the Deployment Backend upgrade that installs the module may run with allow_not_installed.
    legacy = (
        f"test -f {shlex.quote(str(ledger))} || "
        f"docker compose --env-file {shlex.quote(env_file)} -p deployment-backend -f {shlex.quote(compose)} "
        "run -T --rm --no-deps --entrypoint python dashboard-worker -c 'import sandbox.factory_reservations' "
        f"</dev/null >/dev/null 2>&1 || {{ echo 'Deployment Backend predates Factory Reservations' >&2; "
        f"exit {NOT_INSTALLED_EXIT_STATUS}; }}; "
    )
    return (
        f"test -f {shlex.quote(compose)} || {missing}; "
        + legacy
        + f"docker compose --env-file {shlex.quote(env_file)} -p deployment-backend -f {shlex.quote(compose)} "
        "run -T --rm --no-deps --entrypoint python dashboard-worker -m sandbox.factory_reservations._operator"
    )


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
        request = json.dumps({"op": operation, **fields}).encode("utf-8")
        try:
            command = build_ssh_cmd(self._config, operator_command())
        except HostKeyError as exc:
            raise ReservationUnavailable(str(exc)) from exc
        try:
            completed = self._runner(
                command, input=request, capture_output=True, timeout=OPERATOR_TIMEOUT_SECONDS, check=False
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ReservationUnavailable(f"The Factory Host reservation ledger did not answer: {exc}") from exc
        if completed.returncode == NOT_INSTALLED_EXIT_STATUS:
            raise ReservationNotInstalled(
                "The Factory Host has no reservation ledger because the Deployment Backend is not installed."
            )
        payload = _last_json(completed.stdout)
        if payload is None:
            detail = (completed.stderr or b"").decode("utf-8", "replace").strip()[-400:]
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
        return resolve_vps_ssh_config(remote_dir=DEPLOYMENT_BACKEND_DIR, dotenv=dotenv)
    except (ValueError, FileNotFoundError) as exc:
        raise ReservationUnavailable(f"Cannot reach the Factory Host to read reservations: {exc}") from exc


def resolve_transport(config=None):
    """The ledger this process should use: the local file on the Factory Host, otherwise SSH to it."""
    state_dir = Path(os.environ.get(HOST_STATE_ENV) or DEFAULT_HOST_STATE_DIR)
    if state_dir.is_dir():
        return ReservationLedger(state_dir / LEDGER_FILE)
    return RemoteLedger(config if config is not None else host_config())


def reserve_scope(scope: str, purpose: str, *, config=None, allow_not_installed: bool = False):
    """Context manager that holds `scope` for the length of a command. Raises ReservationError when refused.

    `allow_not_installed` is for the Deployment Backend install alone, the one command that creates the ledger.
    """
    return held(resolve_transport(config), scope=scope, purpose=purpose, allow_not_installed=allow_not_installed)


def run_reserved(
    scope: str | None, purpose: str, call: Callable[[], T], *, config=None, allow_not_installed: bool = False,
) -> T | int:
    """Runs `call` under `scope`; a refused or unreachable reservation prints the reason and returns an exit status.

    A `scope` of None means the work changes no factory or shared host, so it runs without a reservation.
    """
    if scope is None:
        return call()
    try:
        with reserve_scope(scope, purpose, config=config, allow_not_installed=allow_not_installed):
            return call()
    except ReservationError as exc:
        return report_refusal(exc)


def report_refusal(exc: ReservationError) -> int:
    """Prints why a command could not run under its reservation and returns the command's exit status."""
    print(f"❌ {exc}", file=sys.stderr)
    return BLOCKED_EXIT_STATUS if is_blocked(exc) else 1
