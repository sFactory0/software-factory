"""``modal-sandbox doctor credentials``: which credentials for the Factory Host and Resource Plane are usable.

Each line is a name and a state, never a value. The map in ``sandbox.credentials_map`` is the single list of
credentials; AGENTS.md renders the same table, and a drift test keeps the two and ``.env.example`` aligned.
The admin token gets one cheap authenticated read-only call (``list_projects``), so ``accepted`` / ``rejected`` /
``unreachable`` is real, not just "present". ``build_report`` is the structured form the CLI text is rendered from; the Factory Backend's credential health panel reads the same form (ADR 0227).
"""

from __future__ import annotations

import argparse
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
import os
import sys
from typing import Any

import httpx

from sandbox import host_ssh
from sandbox._token_origin import credential_sources
from sandbox.config import parse_env_file, resolve_factory_root
from sandbox.credentials_map import CREDENTIALS, Credential, credential_names

from ._resolve import PinStatus, pin_status

TOKEN_NAMES = ("RESOURCE_PLANE_ADMIN_TOKEN", "RESOURCE_PLANE_TOKEN", "DB_HOST_TOKEN")
DOMAIN_NAMES = ("RESOURCE_PLANE_DOMAIN", "RESOURCE_PLANE_URL", "DB_HOST_URL")
DOTENV_NAMES = credential_names()


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="modal-sandbox doctor",
        description="Check the factory's setup on this machine. Values are never printed.",
    )
    commands = parser.add_subparsers(dest="command", metavar="<command>")
    creds = commands.add_parser(
        "credentials",
        help="List each Factory Host and Resource Plane credential as set/unset; check the admin token and the "
        "pinned SSH host key.",
    )
    creds.add_argument(
        "--timeout",
        type=float,
        default=10.0,
        metavar="SECONDS",
        help="Timeout of the one Resource Plane call (default: 10).",
    )
    commands.add_parser(
        "credential-locations",
        help="Report Resource Plane credential locations outside staging.env (names only).",
    )
    return parser


def _find(names: tuple[str, ...], dotenv: Mapping[str, str]) -> tuple[str, str] | None:
    """``(name, where)`` of the first name that has a non-empty value in the environment, then the factory-root .env."""
    for where, source in (("environment", os.environ), (".env", dotenv)):
        for name in names:
            if str(source.get(name, "")).strip():
                return name, where
    return None


@contextmanager
def _dotenv_visible(dotenv: Mapping[str, str]) -> Iterator[None]:
    """Lets the existing resolver see the factory-root .env values this check reports, then restores the environment."""
    added = [
        k
        for k in DOTENV_NAMES
        if str(dotenv.get(k, "")).strip() and not os.environ.get(k)
    ]
    for key in added:
        os.environ[key] = str(dotenv[key])
    try:
        yield
    finally:
        for key in added:
            os.environ.pop(key, None)


SAVED_NOTE = "saved in Factory Settings > Connections"
_ORIGINS = {"environment": "environment", ".env": "dotenv"}
_PROBE_VALUES = {
    "accepted": "accepted",
    "rejected": "rejected",
    "unreachable": "unreachable",
    "not checked": "not-checked",
}
SavedFor = Callable[[tuple[str, ...]], str | None]


@dataclass(frozen=True)
class Row:
    """One report line: a credential (``label``), or an explanation under the credential above it (no label)."""

    group: str
    label: str
    state: str  # what the CLI prints, for example "set", "unset", "set, accepted" or "pinned"
    note: str = ""
    ok: bool = True
    base: str = ""  # the structured state: set, unset, pinned, unpinned or unknown
    origin: str | None = None  # a set value's source: saved, environment, dotenv, dashboard, default or derived
    probe: str | None = None  # the admin token's check: not-run, accepted, rejected, unreachable or not-checked


@dataclass(frozen=True)
class Report:
    rows: tuple[Row, ...]

    @property
    def problems(self) -> int:
        return sum(1 for row in self.rows if not row.ok)


def _base(state: str) -> str:
    if state.startswith("set"):
        return "set"
    return "unset" if state.startswith("unset") else state


def _host_key_line(
    host: str | None, port: int, status_fn: Callable[[str, int], PinStatus]
) -> tuple[str, str]:
    if not host:
        return (
            "unknown",
            "FACTORY_HOST_SSH_HOST is unset, so there is no host to check",
        )
    status = status_fn(host, port)
    if status.state == "connection":
        return "pinned", "from the Factory Host connection saved in the Dashboard"
    if status.state == "local":
        return "pinned", "from the local known_hosts file"
    if status.state == "store":
        return (
            "pinned",
            "from the Factory Config Store; the first SSH command copies it to this machine",
        )
    if status.state == "unreachable":
        return "unknown", status.detail
    return "unpinned", "run: modal-sandbox host pin"


def _presence(
    credential: Credential, dotenv: Mapping[str, str], saved_for: SavedFor | None
) -> tuple[str, str, bool, str | None]:
    saved = saved_for(credential.names) if saved_for and credential.names else None
    if saved:
        return "set", SAVED_NOTE, True, "saved"
    found = _find(credential.names, dotenv) if credential.names else None
    if found:
        name, where = found
        if where == "environment" and credential_sources().get(name) == "dashboard":
            return "set", "delivered by the Factory Dashboard from saved settings", True, "dashboard"
        note = (
            f"read from {name}, a fallback name, in the {where}"
            if name != credential.names[0]
            else ""
        )
        if not note and where == ".env":
            note = "read from the .env"
        return "set", note, True, _ORIGINS[where]
    if credential.default:
        return (
            "set",
            f"default {credential.default}",
            not credential.problem_when_missing,
            "default",
        )
    return "unset", credential.note, not credential.problem_when_missing, None


def _domain_line(
    dotenv: Mapping[str, str], saved_for: SavedFor | None
) -> tuple[str, str, bool, str | None]:
    if saved_for and saved_for(DOMAIN_NAMES):
        return "set", SAVED_NOTE, True, "saved"
    found = _find(DOMAIN_NAMES, dotenv)
    if found:
        name, where = found
        note = (
            f"read from {name}, a fallback name, in the {where}"
            if name != DOMAIN_NAMES[0]
            else ""
        )
        if not note and where == ".env":
            note = "read from the .env"
        return "set", note, True, _ORIGINS[where]
    if _find(("APPS_BASE_DOMAIN",), dotenv):
        return "set", "derived from APPS_BASE_DOMAIN", True, "derived"
    return "unset", "", False, None


@dataclass(frozen=True)
class _Token:
    state: str
    note: str
    ok: bool
    origin: str | None
    probe: str
    detail: str = ""


def _token_line(
    dotenv: Mapping[str, str],
    timeout: float,
    client: httpx.Client | None,
    call: Callable[..., Any] | None,
    saved_for: SavedFor | None,
    probe: bool,
) -> _Token:
    from sandbox.host_config._admin_token_probe import probe_admin_token

    saved = saved_for(TOKEN_NAMES) if saved_for else None
    found = None if saved else _find(TOKEN_NAMES, dotenv)
    if not saved and not found:
        return _Token("unset", "not checked", False, None, "not-checked")
    if saved:
        origin, note = "saved", SAVED_NOTE
    else:
        name, where = found
        if where == "environment" and credential_sources().get(name) == "dashboard":
            origin = "dashboard"
            note = "delivered by the Factory Dashboard from the saved Resource Plane connection"
        else:
            origin = _ORIGINS[where]
            note = (
                f"read from {name}, a fallback name, in the {where}"
                if name != TOKEN_NAMES[0]
                else f"read from the {where}"
            )
    if not probe:
        return _Token("set", note, True, origin, "not-run")
    with _dotenv_visible(dotenv):
        verdict, detail = probe_admin_token(timeout, client, call)
    return _Token(
        f"set, {verdict}", note, verdict == "accepted", origin, _PROBE_VALUES[verdict], detail
    )


def build_report(
    timeout: float,
    *,
    dotenv: Mapping[str, str],
    client: httpx.Client | None = None,
    call: Callable[..., Any] | None = None,
    status_fn: Callable[[str, int], PinStatus] = pin_status,
    saved_for: SavedFor | None = None,
    probe: bool = True,
) -> Report:
    """Every credential of the map with its state. Reads the environment and ``dotenv``; calls the Resource Plane only when ``probe``."""
    try:
        port = int(
            host_ssh.read_sources(host_ssh.PORT, environ=os.environ, dotenv=dotenv)
            or 22
        )
    except ValueError:
        port = 22
    host = (
        host_ssh.read_sources(host_ssh.HOST, environ=os.environ, dotenv=dotenv)
        or None
    )
    rows: list[Row] = []
    for credential in CREDENTIALS:
        if credential.check == "host-key":
            state, note = _host_key_line(host, port, status_fn)
            rows.append(Row(credential.group, credential.label, state, note, state == "pinned", state))
        elif credential.check == "domain":
            state, note, ok, origin = _domain_line(dotenv, saved_for)
            rows.append(Row(credential.group, credential.label, state, note, ok, _base(state), origin))
        elif credential.check == "admin-token":
            token = _token_line(dotenv, timeout, client, call, saved_for, probe)
            rows.append(
                Row(
                    credential.group,
                    credential.label,
                    token.state,
                    token.note,
                    token.ok,
                    _base(token.state),
                    token.origin,
                    token.probe,
                )
            )
            if token.detail:
                rows.append(Row(credential.group, "", "", token.detail))
        else:
            state, note, ok, origin = _presence(credential, dotenv, saved_for)
            rows.append(Row(credential.group, credential.label, state, note, ok, _base(state), origin))
    return Report(tuple(rows))


def format_report(report: Report) -> str:
    """The CLI text: the lines ``doctor credentials`` has always printed."""
    lines = ["Credentials for the Factory Host and the Resource Plane (values are never shown):"]
    width = max((len(row.label) for row in report.rows), default=0)
    group = None
    for row in report.rows:
        if row.group != group:
            lines.append(f"\n  {row.group}:")
            group = row.group
        if row.label:
            lines.append(f"    {row.label:<{width}}  {row.state}" + (f"  ({row.note})" if row.note else ""))
        else:
            lines.append(f"      {row.note}")
    if any(row.state.startswith("unset") for row in report.rows):
        lines.append(
            "Only the process environment and the factory-root .env are read. On a Factory Host, or if the value is kept in a saved Connection, it can be set there and still show as unset here."
        )
    lines.append("All good." if not report.problems else f"{report.problems} item(s) need attention.")
    return "\n".join(lines)


def _host_config_lookup() -> SavedFor | None:
    """Inside a Factory Backend process the saved Host Configuration answers presence; a host shell reads only the environment."""
    from sandbox.host_config import HostConfig, on_factory_host

    if not on_factory_host():
        return None
    return HostConfig().saved_for


def run_credentials(
    args: argparse.Namespace,
    *,
    dotenv: Mapping[str, str] | None = None,
    client: httpx.Client | None = None,
    call: Callable[..., Any] | None = None,
    status_fn: Callable[[str, int], PinStatus] = pin_status,
    saved_for: SavedFor | None = None,
) -> int:
    if dotenv is None:
        root = resolve_factory_root()
        dotenv = parse_env_file(root / ".env") if (root / ".env").is_file() else {}
    report = build_report(
        args.timeout,
        dotenv=dotenv,
        client=client,
        call=call,
        status_fn=status_fn,
        saved_for=saved_for or _host_config_lookup(),
    )
    print(format_report(report))
    return 0 if not report.problems else 1


def main(argv: list[str], **deps: Any) -> int:
    parser = create_parser()
    args = parser.parse_args(argv)
    if args.command == "credential-locations":
        from ._credential_report import run_credential_locations

        store = deps.pop("store", None)
        if store is None:
            from sandbox.environment_records._remote_store import open_project_record_store

            try:
                store = open_project_record_store()
            except Exception as exc:  # noqa: BLE001 - store errors may contain response content
                print(
                    f"repository environment record store could not be opened ({type(exc).__name__}).",
                    file=sys.stderr,
                )
                return 1
        try:
            return run_credential_locations(store=store, **deps)
        except Exception as exc:  # noqa: BLE001 - report errors must never expose decrypted content
            print(
                f"Credential locations report could not be completed ({type(exc).__name__}).",
                file=sys.stderr,
            )
            return 1
    if args.command != "credentials":
        parser.print_help(sys.stderr)
        return 2
    return run_credentials(args, **deps)
