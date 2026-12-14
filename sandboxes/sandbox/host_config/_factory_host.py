"""The verified Factory Host connection saved in Factory Settings (ADR 0185).

One record holds the address, SSH user and port, the private key, and the public host keys the operator confirmed in
the Dashboard. It is stored as a secret Host Configuration value, launched only into factory-repository sandboxes,
and pushed to the Deployment Backend's active snapshot when it is activated. The bootstrap environment remains the
source for first installation and explicit recovery, and a saved record always wins over it. A candidate may also be
loaded from the Project Store on explicit operator action; it is not stored until the operator confirms a fingerprint
and the SSH test passes.
"""

from __future__ import annotations

import logging
import os
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Mapping

import httpx
from pydantic import BaseModel, Field

from . import _state, _validators as validators
from ._errors import Rejected, Unavailable
from ._service import HostConfig
from .._masking import mask_hint

SECRET_NAME = "factory_host_connection"
DEFAULT_DEPLOYMENT_URL = "http://deployment-backend-api:8000"
_SSH_VARIABLES = (
    "RESOURCE_PLANE_SSH_HOST", "RESOURCE_PLANE_SSH_USER", "RESOURCE_PLANE_SSH_PORT",
    "RESOURCE_PLANE_SSH_KEY", "RESOURCE_PLANE_SSH_PRIVATE_KEY", "FACTORY_HOST_KNOWN_HOSTS",
    "DEPLOYMENT_HOST_SSH_HOST", "DEPLOYMENT_HOST_SSH_USER", "DEPLOYMENT_HOST_SSH_PORT", "DEPLOYMENT_HOST_SSH_KEY",
)

logger = logging.getLogger(__name__)


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class HostKey(BaseModel):
    """One confirmed public host key; all fields are public."""

    key_type: str
    public_key: str
    fingerprint: str


class Connection(BaseModel):
    """One activated Factory Host connection; the private key never appears in a view or repr."""

    host: str
    user: str = "root"
    port: int = 22
    private_key: str = Field(repr=False)
    keys: list[HostKey] = Field(default_factory=list)
    activated_at: str = Field(default_factory=_now)
    verified_at: str = Field(default_factory=_now)


def known_hosts_text(connection: Connection) -> str:
    from ..host_key._known_hosts import host_pattern

    pattern = host_pattern(connection.host, connection.port)
    return "".join(f"{pattern} {key.key_type} {key.public_key}\n" for key in connection.keys)


def _parse(raw: str) -> Connection | None:
    try:
        return Connection.model_validate_json(raw)
    except Exception:  # noqa: BLE001 - a corrupt legacy value must not break Settings or a launch
        logger.warning("Ignoring a malformed %s value.", SECRET_NAME)
        return None


def load(config: HostConfig | None = None) -> Connection | None:
    """The saved connection, or ``None`` when nothing has been activated."""
    config = config or HostConfig()
    try:
        key = config.registry.get(SECRET_NAME)
        entry = _state.read(config.store, key, config._environ)
    except KeyError:
        return None
    return _parse(entry.value) if entry is not None else None


def _store(config: HostConfig, connection: Connection) -> None:
    value = connection.model_dump_json()

    def transition(record: _state.Record) -> None:
        if SECRET_NAME not in record.seeded:
            record.seeded.append(SECRET_NAME)
        record.entries[SECRET_NAME] = _state.Entry(value=value)

    _state.modify(config.store, _state.CREDENTIALS_RECORD, transition)


def _bootstrap_environment() -> dict[str, str | None]:
    host = (os.environ.get("RESOURCE_PLANE_SSH_HOST") or os.environ.get("DEPLOYMENT_HOST_SSH_HOST") or "").strip()
    user = (os.environ.get("RESOURCE_PLANE_SSH_USER") or os.environ.get("DEPLOYMENT_HOST_SSH_USER") or "").strip()
    port = (os.environ.get("RESOURCE_PLANE_SSH_PORT") or os.environ.get("DEPLOYMENT_HOST_SSH_PORT") or "").strip()
    return {"host": host or None, "user": user or ("root" if host else None), "port": port or ("22" if host else None)}


def _private_key_hint(value: str) -> str:
    """A hint from the key body, not its footer, so it identifies the key without revealing it."""
    body = "".join(line.strip() for line in value.splitlines() if line.strip() and not line.startswith("-----"))
    return mask_hint(body)


def view(config: HostConfig | None = None) -> dict:
    """The non-secret Dashboard view; the private key is never returned."""
    config = config or HostConfig()
    connection = load(config)
    if connection is None:
        bootstrap = _bootstrap_environment()
        return {
            "configured": False, "source": "bootstrap" if bootstrap["host"] else None,
            "host": bootstrap["host"], "user": bootstrap["user"], "port": bootstrap["port"],
            "private_key_hint": None, "keys": [], "activated_at": None, "verified_at": None,
        }
    return {
        "configured": True, "source": "saved", "host": connection.host, "user": connection.user,
        "port": str(connection.port), "private_key_hint": _private_key_hint(connection.private_key),
        "keys": [{"key_type": key.key_type, "fingerprint": key.fingerprint} for key in connection.keys],
        "activated_at": connection.activated_at, "verified_at": connection.verified_at,
    }


def _project_store_bundle() -> dict | None:
    """Read the software-factory environment bundle from the Project Store (ADR 0182)."""
    from ..env_store import fetch_vault_env_bundle
    from ..provenance import FACTORY_REPOSITORY_NAME

    return fetch_vault_env_bundle(repo_name=FACTORY_REPOSITORY_NAME)


def _project_store_key(env: dict[str, str], files: dict[str, str], mappings: list) -> str | None:
    direct = (env.get("RESOURCE_PLANE_SSH_PRIVATE_KEY") or "").strip()
    if direct:
        return direct
    wanted = (env.get("RESOURCE_PLANE_SSH_KEY") or "").strip()
    if not wanted:
        return None
    for source, destination in mappings:
        if str(destination).strip() == wanted:
            value = files.get(str(source))
            return value.strip() if isinstance(value, str) and value.strip() else None
    value = files.get(wanted)
    return value.strip() if isinstance(value, str) and value.strip() else None


def _candidate_values(*, load_bundle: Callable | None = None) -> tuple[dict, str | None]:
    """The non-secret candidate view and, internally only, the private key loaded from the Project Store."""
    from ..env_store import parse_env_text

    try:
        bundle = (load_bundle or _project_store_bundle)()
    except Exception:  # noqa: BLE001 - store and decryption errors may carry secret material
        raise Unavailable("The Project Store environment could not be read.") from None
    files = (bundle or {}).get("files") or {}
    env_text = files.get("default.env")
    if not env_text:
        raise Rejected(
            "The Project Store has no software-factory environment. Import the project records or enter the connection manually."
        )
    env = parse_env_text(env_text)
    host = (env.get("RESOURCE_PLANE_SSH_HOST") or env.get("DEPLOYMENT_HOST_SSH_HOST") or "").strip()
    if not host:
        raise Rejected("The Project Store environment has no SSH host. Enter the connection manually.")
    user = (env.get("RESOURCE_PLANE_SSH_USER") or env.get("DEPLOYMENT_HOST_SSH_USER") or "root").strip()
    port = (env.get("RESOURCE_PLANE_SSH_PORT") or env.get("DEPLOYMENT_HOST_SSH_PORT") or "22").strip()
    host, user, port = validators.ssh_host(host), validators.ssh_user(user), validators.ssh_port(port)
    key_value = _project_store_key(env, files, (bundle or {}).get("mappings") or [])
    if key_value:
        try:
            key_value = validators.ssh_private_key(key_value)
        except Rejected:
            key_value = None
    warning = None if key_value else "The Project Store has no readable private key. Paste a key to activate."
    return {
        "source": "project-store",
        "host": host,
        "user": user,
        "port": port,
        "private_key_hint": _private_key_hint(key_value) if key_value else None,
        "key_available": bool(key_value),
        "detail": "Loaded from the Project Store environment for software-factory.",
        "warning": warning,
    }, key_value


def candidate(*, load_bundle: Callable | None = None) -> dict:
    """Load candidate connection values on explicit operator action; the private key never leaves the backend."""
    return _candidate_values(load_bundle=load_bundle)[0]


def probe(host: str, port: int | str, *, scan: Callable | None = None) -> dict:
    """Fetch untrusted host keys for operator confirmation; nothing is stored."""
    from ..host_key._scan import ScanError, scan_host_keys

    host = validators.ssh_host(str(host))
    port = int(validators.ssh_port(str(port)))
    try:
        keys = (scan or scan_host_keys)(host, port)
    except ScanError as exc:
        raise Unavailable(str(exc)) from None
    return {
        "host": host, "port": str(port),
        "keys": [{"key_type": key.key_type, "fingerprint": key.fingerprint} for key in keys],
    }


def _render_known_hosts(host: str, port: int, keys: list[HostKey]) -> str:
    from ..host_key._known_hosts import host_pattern

    pattern = host_pattern(host, port)
    return "".join(f"{pattern} {key.key_type} {key.public_key}\n" for key in keys)


def verify_ssh(host: str, user: str, port: int, private_key: str, keys: list[HostKey], *, timeout: int = 15) -> None:
    """Run one strict, key-only SSH command against the confirmed host keys; raise fixed-text failures."""
    host, user = validators.ssh_host(host), validators.ssh_user(user)
    port = int(validators.ssh_port(str(port)))
    if not keys:
        raise Rejected("Confirm at least one host key fingerprint before activating the connection.")
    with tempfile.TemporaryDirectory(prefix="factory-host-connect-") as directory:
        key_path = Path(directory) / "id_ed25519"
        key_path.write_text(validators.ssh_private_key(private_key), encoding="utf-8")
        key_path.chmod(0o600)
        known_hosts = Path(directory) / "known_hosts"
        known_hosts.write_text(_render_known_hosts(host, port, keys), encoding="utf-8")
        known_hosts.chmod(0o600)
        from .._infra_helpers import VpsSshConfig, build_ssh_cmd

        command = build_ssh_cmd(
            VpsSshConfig(host=host, user=user, port=port, key_path=key_path),
            "exit 0",
            known_hosts=known_hosts,
            extra_options=(
                "BatchMode=yes", "IdentitiesOnly=yes", "PasswordAuthentication=no", f"ConnectTimeout={timeout}",
            ),
        )
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=timeout + 10, check=False)
        except FileNotFoundError:
            raise Unavailable("The SSH client is not installed on the Factory Host.") from None
        except subprocess.TimeoutExpired:
            raise Unavailable(f"No SSH answer from {host}:{port} within {timeout}s.") from None
        except OSError as exc:
            raise Unavailable(f"Cannot run SSH: {type(exc).__name__}.") from None
    if result.returncode == 0:
        return
    from ..host_key._resolve import explain_ssh_failure

    explanation = explain_ssh_failure(result.stderr or "", host, port)
    if explanation:
        raise Rejected(explanation)
    detail = next((line.strip() for line in (result.stderr or "").splitlines() if line.strip()), "")
    raise Rejected(f"SSH verification failed: {detail[:300] or 'the host refused the connection.'}")


def _confirmed_keys(scanned: list, fingerprints: set[str]) -> list[HostKey]:
    keys = [
        HostKey(key_type=key.key_type, public_key=key.key, fingerprint=key.fingerprint)
        for key in scanned if key.fingerprint in fingerprints
    ]
    missing = fingerprints - {key.fingerprint for key in keys}
    if missing:
        raise Rejected("A confirmed host key fingerprint changed. Fetch the host keys again and compare the new fingerprint.")
    return keys


def sync_deployment(connection: Connection, *, post: Callable | None = None) -> dict:
    """Update the Deployment Backend's active snapshot, which workers keep after this backend is unavailable."""
    origin = (os.environ.get("DEPLOYMENT_BACKEND_URL") or "").strip().rstrip("/")
    if not origin and os.environ.get("FACTORY_LOCAL_FACTORY") == "1":
        return {"synced": False, "state": "unavailable", "detail": "No Deployment Backend is configured."}
    origin = origin or DEFAULT_DEPLOYMENT_URL
    auth = (os.environ.get("WEB_UI_USERNAME", ""), os.environ.get("WEB_UI_PASSWORD", ""))
    payload = {
        "host": connection.host, "user": connection.user, "port": connection.port,
        "private_key": connection.private_key, "known_hosts": known_hosts_text(connection),
    }
    try:
        result = (post or httpx.post)(f"{origin}/api/config/connection", json=payload, auth=auth, timeout=30)
        if result.status_code == 200:
            return {"synced": True, "state": "synced", "detail": "Deployment Backend configuration updated."}
        detail = "Deployment Backend refused the update."
        try:
            body = result.json()
            if isinstance(body, dict) and isinstance(body.get("detail"), str):
                detail = body["detail"][:300]
        except ValueError:
            pass
        return {"synced": False, "state": "refused", "detail": detail}
    except httpx.HTTPError:
        return {
            "synced": False, "state": "unavailable",
            "detail": "Deployment Backend could not be reached; its active snapshot is unchanged.",
        }


def activate(
    host: str, user: str, port: int | str, fingerprints: list[str], private_key: str | None = None,
    *, config: HostConfig | None = None, scan: Callable | None = None,
    verify: Callable | None = None, sync: Callable | None = None,
    use_project_store_key: bool = False, load_bundle: Callable | None = None,
) -> dict:
    """Verify a replacement in full, then store and deliver it. A failure leaves the working connection untouched."""
    from ..host_key._scan import ScanError, scan_host_keys

    config = config or HostConfig()
    host, user, port = validators.ssh_host(str(host)), validators.ssh_user(str(user)), int(validators.ssh_port(str(port)))
    confirmed = [validators.ssh_fingerprint(str(value)) for value in (fingerprints or [])]
    if not confirmed:
        raise Rejected("Confirm at least one host key fingerprint before activating the connection.")
    if use_project_store_key and private_key and private_key.strip():
        raise Rejected("Choose either the loaded Project Store key or a pasted private key.")
    existing = load(config)
    if use_project_store_key:
        loaded, key_value = _candidate_values(load_bundle=load_bundle)
        if not key_value:
            raise Rejected("The Project Store has no readable private key. Paste one to activate.")
        if (host, user, port) != (loaded["host"], loaded["user"], int(loaded["port"])):
            raise Rejected("The loaded key belongs to the Project Store host. Paste a key to use a different host.")
    else:
        key_value = validators.ssh_private_key(private_key) if private_key and private_key.strip() else (
            existing.private_key if existing else None
        )
        if not key_value:
            raise Rejected("Paste the SSH private key for the Factory Host connection.")
    try:
        scanned = (scan or scan_host_keys)(host, port)
    except ScanError as exc:
        raise Unavailable(str(exc)) from None
    keys = _confirmed_keys(scanned, set(confirmed))
    (verify or verify_ssh)(host, user, port, key_value, keys)
    connection = Connection(host=host, user=user, port=port, private_key=key_value, keys=keys)
    _store(config, connection)
    try:
        deployment = (sync or sync_deployment)(connection)
    except Exception:  # noqa: BLE001 - the connection is saved; deployment delivery is reported separately
        deployment = {
            "synced": False, "state": "unavailable",
            "detail": "Deployment Backend could not be updated; its active snapshot is unchanged.",
        }
    return {"item": view(config), "deployment": deployment}


def test_saved(*, config: HostConfig | None = None, verify: Callable | None = None) -> dict:
    """Test the active connection without changing it."""
    config = config or HostConfig()
    connection = load(config)
    if connection is None:
        raise Rejected("No Factory Host connection is saved yet.")
    (verify or verify_ssh)(connection.host, connection.user, connection.port, connection.private_key, connection.keys)
    return {"ok": True, "detail": "The saved connection answered over SSH."}


def saved_pin_text(config: HostConfig | None = None) -> str | None:
    connection = load(config)
    return known_hosts_text(connection) if connection else None


def apply_launch_secrets(
    filtered: dict[str, str],
    target_repository: str | None,
    factory_repository: str | None = None,
) -> None:
    """Deliver the saved connection only to factory-repository launches; never to a project sandbox."""
    from sandbox.provenance import is_factory_repository

    connection = load()
    if not is_factory_repository(target_repository, factory_repository):
        for variable in _SSH_VARIABLES:
            filtered.pop(variable, None)
        return
    if connection is None:
        return
    for variable in _SSH_VARIABLES:
        filtered.pop(variable, None)
    filtered.update({
        "RESOURCE_PLANE_SSH_HOST": connection.host,
        "RESOURCE_PLANE_SSH_USER": connection.user,
        "RESOURCE_PLANE_SSH_PORT": str(connection.port),
        "RESOURCE_PLANE_SSH_PRIVATE_KEY": connection.private_key,
        "FACTORY_HOST_KNOWN_HOSTS": known_hosts_text(connection),
    })


def factory_host_delivered(env: Mapping[str, str]) -> bool:
    """Whether this launch's filtered environment carries the Factory Host SSH connection (ADR 0194)."""
    return bool(env.get("RESOURCE_PLANE_SSH_HOST") and env.get("RESOURCE_PLANE_SSH_PRIVATE_KEY"))
