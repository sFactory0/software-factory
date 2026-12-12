"""``modal-sandbox doctor credentials``: which credentials for the Factory Host and Resource Plane are usable.

Each line is a name and a state, never a value. The map in ``sandbox.credentials_map`` is the single list of
credentials; AGENTS.md renders the same table, and a drift test keeps the two and ``.env.example`` aligned.
The admin token gets one cheap authenticated read-only call (``list_projects``), so ``accepted`` / ``rejected`` /
``unreachable`` is real, not just "present".
"""

from __future__ import annotations

import argparse
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
import os
import sys
from typing import Any

import httpx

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


def _setting(names: str | tuple[str, ...], dotenv: Mapping[str, str]) -> str:
    if isinstance(names, str):
        names = (names,)
    for name in names:
        value = (os.environ.get(name) or str(dotenv.get(name, ""))).strip()
        if value:
            return value
    return ""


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


def _token_state(
    timeout: float, client: httpx.Client | None, call: Callable[..., Any] | None
) -> tuple[str, str]:
    from sandbox.db_host_client import (
        ResourcePlaneAuthError,
        call_mcp_tool,
        resolve_db_host_config,
    )

    try:
        config = resolve_db_host_config()
    except ValueError as exc:
        return "not checked", str(exc)
    try:
        (call or call_mcp_tool)(
            config.base_url,
            config.admin_token,
            "list_projects",
            {},
            timeout=timeout,
            client=client,
        )
    except ResourcePlaneAuthError as exc:
        return "rejected", str(exc)
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        if code == 403:
            return (
                "rejected",
                f"{config.base_url} answered HTTP 403 Forbidden to the admin token.",
            )
        return "unreachable", f"{config.base_url} answered HTTP {code}."
    except (httpx.TransportError, OSError) as exc:
        return "unreachable", f"cannot reach {config.base_url} ({type(exc).__name__})."
    except RuntimeError:
        return (
            "accepted",
            "",
        )  # the server authenticated the call and then refused the tool: the token itself is fine
    except ValueError:
        return (
            "unreachable",
            f"{config.base_url} gave an answer that is not a Resource Plane response.",
        )
    return "accepted", ""


def _host_key_line(
    host: str | None, port: int, status_fn: Callable[[str, int], PinStatus]
) -> tuple[str, str]:
    if not host:
        return (
            "unknown",
            "RESOURCE_PLANE_SSH_HOST is unset, so there is no host to check",
        )
    status = status_fn(host, port)
    if status.state == "connection":
        return "pinned", "from the Factory Host connection saved in the Dashboard"
    if status.state == "local":
        return "pinned", "from the local known_hosts file"
    if status.state == "store":
        return (
            "pinned",
            "from the Central Config Store; the first SSH command copies it to this machine",
        )
    if status.state == "unreachable":
        return "unknown", status.detail
    return "unpinned", "run: modal-sandbox host pin"


def _presence(
    credential: Credential, dotenv: Mapping[str, str]
) -> tuple[str, str, bool]:
    found = _find(credential.names, dotenv) if credential.names else None
    if found:
        name, where = found
        if where == "environment" and credential_sources().get(name) == "dashboard":
            return "set", "delivered by the Factory Dashboard from saved settings", True
        note = (
            f"read from {name}, a fallback name, in the {where}"
            if name != credential.names[0]
            else ""
        )
        if not note and where == ".env":
            note = "read from the .env"
        return "set", note, True
    if credential.default:
        return (
            "set",
            f"default {credential.default}",
            not credential.problem_when_missing,
        )
    return "unset", credential.note, not credential.problem_when_missing


def _domain_line(dotenv: Mapping[str, str]) -> tuple[str, str, bool]:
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
        return "set", note, True
    if _find(("APPS_BASE_DOMAIN",), dotenv):
        return "set", "derived from APPS_BASE_DOMAIN", True
    return "unset", "", False


def _token_line(
    dotenv: Mapping[str, str],
    timeout: float,
    client: httpx.Client | None,
    call: Callable[..., Any] | None,
) -> tuple[str, str, bool, str]:
    found = _find(TOKEN_NAMES, dotenv)
    if not found:
        return "unset", "not checked", False, ""
    name, where = found
    with _dotenv_visible(dotenv):
        state, detail = _token_state(timeout, client, call)
    if where == "environment" and credential_sources().get(name) == "dashboard":
        origin = "delivered by the Factory Dashboard from the saved Resource Plane connection"
    else:
        origin = (
            f"read from {name}, a fallback name, in the {where}"
            if name != TOKEN_NAMES[0]
            else f"read from the {where}"
        )
    return f"set, {state}", origin, state == "accepted", detail


def run_credentials(
    args: argparse.Namespace,
    *,
    dotenv: Mapping[str, str] | None = None,
    client: httpx.Client | None = None,
    call: Callable[..., Any] | None = None,
    status_fn: Callable[[str, int], PinStatus] = pin_status,
) -> int:
    if dotenv is None:
        root = resolve_factory_root()
        dotenv = parse_env_file(root / ".env") if (root / ".env").is_file() else {}
    problems = 0
    rows: list[tuple[str, str, str, str]] = []

    def row(
        group: str, label: str, state: str, note: str = "", *, ok: bool = True
    ) -> None:
        nonlocal problems
        problems += 0 if ok else 1
        rows.append((group, label, state, note))

    try:
        port = int(
            _setting(("RESOURCE_PLANE_SSH_PORT", "DEPLOYMENT_HOST_SSH_PORT"), dotenv)
            or 22
        )
    except ValueError:
        port = 22
    host = (
        _setting(("RESOURCE_PLANE_SSH_HOST", "DEPLOYMENT_HOST_SSH_HOST"), dotenv)
        or None
    )

    for credential in CREDENTIALS:
        if credential.check == "host-key":
            state, note = _host_key_line(host, port, status_fn)
            row(credential.group, credential.label, state, note, ok=state == "pinned")
        elif credential.check == "domain":
            state, note, ok = _domain_line(dotenv)
            row(credential.group, credential.label, state, note, ok=ok)
        elif credential.check == "admin-token":
            state, note, ok, detail = _token_line(dotenv, args.timeout, client, call)
            row(credential.group, credential.label, state, note, ok=ok)
            if detail:
                rows.append((credential.group, "", "", detail))
        else:
            state, note, ok = _presence(credential, dotenv)
            row(credential.group, credential.label, state, note, ok=ok)

    print(
        "Credentials for the Factory Host and the Resource Plane (values are never shown):"
    )
    width = max((len(label) for _, label, _, _ in rows), default=0)
    group = None
    for row_group, label, state, note in rows:
        if row_group != group:
            print(f"\n  {row_group}:")
            group = row_group
        if label:
            print(f"    {label:<{width}}  {state}" + (f"  ({note})" if note else ""))
        else:
            print(f"      {note}")
    if any(state.startswith("unset") for _, _, state, _ in rows):
        print(
            "Only the process environment and the factory-root .env are read. On a Factory Host, or if the value is "
            "kept in a saved Connection, it can be set there and still show as unset here."
        )
    print("All good." if not problems else f"{problems} item(s) need attention.")
    return 0 if not problems else 1


def main(argv: list[str], **deps: Any) -> int:
    parser = create_parser()
    args = parser.parse_args(argv)
    if args.command == "credential-locations":
        from ._credential_report import run_credential_locations

        store = deps.pop("store", None)
        if store is None:
            from sandbox.projects._remote_store import open_project_record_store

            try:
                store = open_project_record_store()
            except Exception as exc:  # noqa: BLE001 - store errors may contain response content
                print(
                    f"Project Store could not be opened ({type(exc).__name__}).",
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
