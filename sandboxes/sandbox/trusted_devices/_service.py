"""Probe, install, test, refresh, and remove operator-approved T3 devices."""

from __future__ import annotations

import re
import threading
import time
from uuid import uuid4

from shared.image import T3_VERSION

from . import _bundle, _commands, _host_access, _ssh, _state, _tailnet, _tailscale_service, _transport
from ._models import DeviceRecord, DeviceState, TrustedDeviceError, now_iso, public_device
_INSTALL_TTL_SECONDS = 15 * 60
_REQUIRED_TOOLS = ("curl", "openssl", "sshKeygen", "ssh", "git")
_DEVICE_ID = re.compile(r"^[a-f0-9]{32}$")
_SAFE_ORIGIN = re.compile(r"^https?://[A-Za-z0-9][A-Za-z0-9.:-]*$")

_locks_guard = threading.Lock()
_locks: dict[tuple[str, str], threading.RLock] = {}


def _lock(store, device_id: str = "state", *, kind: str = "action") -> threading.RLock:
    """Serialize operator actions apart from device delivery, so a delivery request cannot deadlock its caller."""
    key = (str(store.db_path.resolve()), f"{kind}:{device_id}")
    with _locks_guard:
        return _locks.setdefault(key, threading.RLock())


def _client(client=None):
    if client is not None:
        return client
    from sandbox.t3_device_client import AccessClient

    return AccessClient()


def _find(state: DeviceState, device_id: str) -> DeviceRecord:
    row = next((item for item in state.devices if item.id == device_id), None)
    if row is None:
        raise TrustedDeviceError("This device is no longer in Factory Settings.", 404)
    return row


def _safe_platform(environment: dict, device: dict) -> dict:
    platform = environment.get("platform") if isinstance(environment.get("platform"), dict) else {}
    return {
        "os": device.get("os") or platform.get("os"),
        "arch": device.get("arch") or platform.get("arch"),
        "server_version": environment.get("serverVersion"),
    }


def _prune_pending(state: DeviceState) -> DeviceState:
    cutoff = time.time() - 24 * 60 * 60
    from datetime import datetime

    kept = []
    for row in state.devices:
        if row.access_state != "pending" or row.status != "pending":
            kept.append(row)
            continue
        try:
            created = datetime.fromisoformat(row.created_at.replace("Z", "+00:00")).timestamp()
        except ValueError:
            created = 0
        if created >= cutoff:
            kept.append(row)
    state.devices = kept
    return state


def _record(state: DeviceState, device_id: str) -> DeviceRecord:
    return _find(state, device_id).model_copy(deep=True)


def _save(store, device_id: str, update) -> DeviceRecord:
    saved: list[DeviceRecord] = []

    def mutate(state: DeviceState) -> DeviceState:
        row = _find(state, device_id)
        update(row)
        row.updated_at = now_iso()
        row.generation += 1
        saved.append(row.model_copy(deep=True))
        return state

    _state.modify(store, mutate)
    if not saved:
        raise TrustedDeviceError("This device changed while the operation was in progress. Refresh it.")
    return saved[0]


def _raise_remote(store, device_id: str, action: str, exc: Exception) -> None:
    code = getattr(exc, "code", "")
    messages = {
        "offline": "The device is offline. Bring it online and retry.",
        "unauthorized": "Factory's T3 access to this device expired. Remove the device and add it again with a new Pairing URL.",
        "approval_required": "Approve Factory in T3 Code's Sharing & access settings on the device, then create a new Pairing URL and connect again.",
        "unsupported": "This device does not support T3 terminal access. Update T3 Code on the device.",
        "protocol": "T3 could not complete the device operation.",
    }
    status = "offline" if code == "offline" else "error"
    message = str(exc) if isinstance(exc, TrustedDeviceError) else messages.get(code, "The device operation failed.")

    def update(target: DeviceRecord) -> None:
        target.status = status
        target.error = message
        target.last_action = {"action": action, "status": "failed", "detail": message, "at": now_iso()}

    _save(store, device_id, update)
    raise TrustedDeviceError(message, 503 if code == "offline" else 409, code) from None


def available(store=None) -> dict:
    return _bundle.available_access()


def list_devices(store) -> dict:
    state = _state.modify(store, _prune_pending)
    return {
        "devices": [public_device(row) for row in state.devices if row.access_state != "removed"],
        "available": available(store),
    }


def probe(store, pairing_url: str, *, tailscale_device_id: str | None = None, client=None) -> dict:
    if not isinstance(pairing_url, str) or len(pairing_url.strip()) > 4096:
        raise TrustedDeviceError("Paste the Pairing URL shown by T3 Code on the device.", 422)
    linked = None
    if tailscale_device_id:
        linked = _tailscale_service.link_probe(store, pairing_url.strip(), tailscale_device_id)
    tailnet = _tailnet.verified_origin(_tailnet.pairing_origin(pairing_url))
    try:
        result = (client or _client()).probe(pairing_url.strip(), tailnet_origin=tailnet)
    except Exception as exc:  # noqa: BLE001
        code = getattr(exc, "code", "protocol")
        messages = {
            "offline": "The device could not be reached. Check that T3 Code is running and the Pairing URL's address is reachable from the Factory.",
            "unauthorized": "The Pairing URL is invalid, expired, or already used. Create a new one on the device.",
            "approval_required": "Approve Factory in T3 Code's Sharing & access settings on the device, then create a new Pairing URL and connect again.",
            "unsupported": "This device does not support the T3 terminal access this feature needs.",
            "protocol": "The Pairing URL did not describe a usable T3 device.",
        }
        raise TrustedDeviceError(messages.get(code, messages["protocol"]), 422, code) from None
    environment = result.get("environment") or {}
    device = result.get("device") or {}
    session = result.get("session") or {}
    identity = result.get("identity") or {}
    version = environment.get("serverVersion")
    if version != T3_VERSION:
        raise TrustedDeviceError(
            f"The device runs T3 Code {version or 'of an unknown version'}; this Factory requires {T3_VERSION}. "
            f"Install that version on the device (t3 update {T3_VERSION} --allow-downgrade), then create a new Pairing URL.",
            422,
            "unsupported",
        )
    tools = device.get("tools") if isinstance(device.get("tools"), dict) else {}
    missing = [tool for tool in _REQUIRED_TOOLS if not tools.get(tool)]
    if missing:
        names = ", ".join({"sshKeygen": "ssh-keygen"}.get(tool, tool) for tool in missing)
        raise TrustedDeviceError(
            f"The device is missing {names}. Install the tools, then create a new Pairing URL and connect again.",
            422,
            "unsupported",
        )
    origin = session.get("httpBaseUrl")
    if not isinstance(origin, str) or not _SAFE_ORIGIN.match(origin):
        raise TrustedDeviceError("The device did not report a usable T3 address.", 422, "protocol")
    now = now_iso()
    row = DeviceRecord(
        id=uuid4().hex,
        name=(device.get("hostname") or (linked or {}).get("name") or environment.get("label") or "T3 device")[:120],
        environment_id=str(environment.get("environmentId") or ""),
        origin=origin.rstrip("/"),
        platform=_safe_platform(environment, device),
        device={
            "hostname": device.get("hostname"),
            "user": device.get("user"),
            "home": device.get("home"),
            "tools": tools,
        },
        identity=identity,
        session=session,
        tailscale=linked or {},
        access={"organization": available(store).get("organization")},
        created_at=now,
        updated_at=now,
    )
    def add(state: DeviceState) -> DeviceState:
        state.devices = [
            item for item in state.devices
            if not (item.status == "pending" and item.access_state == "pending")
        ]
        state.devices.append(row)
        return state

    _state.modify(store, add)
    return {
        "device": public_device(row),
        "available": available(store),
    }


def install(store, device_id: str, *, client=None) -> dict:
    with _lock(store, device_id):
        row = _record(_state.read(store), device_id)
        if row.access_state == "installed":
            raise TrustedDeviceError("Access is already installed on this device.", 409)
        if row.access_state == "removing":
            raise TrustedDeviceError("This device is being removed. Retry removal before installing access again.", 409)
        access = available(store)
        if not access.get("factory_host"):
            raise TrustedDeviceError("Save and verify the Factory Host connection before installing device access.", 409)
        if not access.get("github"):
            raise TrustedDeviceError(
                "Connect a GitHub Organization in Connections before installing device access.", 409
            )
        origin = _bundle.public_origin()
        if not origin:
            raise TrustedDeviceError(
                "The Factory needs a public HTTPS address before it can install access on another device. "
                "Set APPS_BASE_DOMAIN on the Factory Host.",
                409,
            )
        token = _bundle.new_token()
        command = _commands.install_command(origin, device_id, token)
        if client is not None or not _ssh.available(row):
            _tailnet.verified_origin(row.origin)
        _save(store, device_id, lambda target: _installing(target, token))
        try:
            result = _transport.run(row, command, client=client, timeout=240)
        except Exception as exc:  # noqa: BLE001
            _raise_remote(store, device_id, "install", exc)
        output = str(result.get("output") or "")
        values = _commands.status_values(output)
        _refuse_mismatch(store, device_id, "install", values)
        session = result.get("session")
        message = _commands.error_marker(output)
        if _commands.INSTALLED not in output:
            detail = message or "The installer did not confirm access."
            _save(store, device_id, lambda target: _failed(target, detail, "install", values))
            raise TrustedDeviceError(detail, 502, "protocol")
        verified = values.get("factory_host") == "ok" and values.get("github") == "ok"
        detail = "Access installed and verified." if verified else "Access is installed, but one or more checks failed. Test access to retry."

        def installed(target: DeviceRecord) -> None:
            target.access_state = "installed"
            target.status = "ready" if verified else "error"
            target.error = None if verified else detail
            target.access = _commands.access_from(values, access)
            target.device = _commands.device_with_openshell(target.device, values)
            target.last_checked_at = now_iso()
            target.last_action = {"action": "install", "status": "succeeded" if verified else "partial", "detail": detail, "at": now_iso()}
            target.install_token_hash = None
            target.install_token_expires_at = 0
            target.device_cleaned = False
            target.host_key_removed = False
            if isinstance(session, dict):
                target.session = session

        saved = _save(store, device_id, installed)
        return public_device(saved)


def _installing(target: DeviceRecord, token: str) -> None:
    target.status = "installing"
    target.error = None
    target.install_token_hash = _bundle.token_hash(token)
    target.install_token_expires_at = time.time() + _INSTALL_TTL_SECONDS
    target.install_certificate = None
    target.ssh_public_key = None
    target.access_state = "pending"
    target.device_cleaned = False
    target.host_key_removed = False
    target.last_action = {"action": "install", "status": "running", "detail": "Installing access.", "at": now_iso()}


def _failed(target: DeviceRecord, detail: str, action: str, values: dict[str, str], *, status: str = "error") -> None:
    target.status = status
    target.error = detail[:400]
    if values:
        target.access = {**target.access, "factory_host": values.get("factory_host") == "ok", "github": values.get("github") == "ok"}
    target.last_action = {"action": action, "status": "failed", "detail": detail[:400], "at": now_iso()}


def _refuse_mismatch(store, device_id: str, action: str, values: dict[str, str]) -> None:
    detail = _commands.identity_mismatch(values, device_id)
    if detail is None:
        return
    _save(store, device_id, lambda target: _failed(target, detail, action, {}, status="mismatch"))
    raise TrustedDeviceError(detail, 409, "mismatch")


def _removal_failed(target: DeviceRecord, detail: str, *, offline: bool = False) -> None:
    _failed(target, detail, "remove", {})
    target.access_state = "removing"
    if offline:
        target.status = "offline"


def _agent_run(store, device_id: str, action: str, command: str, *, client=None, timeout: int = 120) -> dict:
    with _lock(store, device_id):
        row = _record(_state.read(store), device_id)
        try:
            return _transport.run(row, command, client=client, timeout=timeout)
        except Exception as exc:  # noqa: BLE001
            _raise_remote(store, device_id, action, exc)


def test(store, device_id: str, *, client=None) -> dict:
    result = _agent_run(store, device_id, "test", _commands.agent_status_command(), client=client)
    output = str(result.get("output") or "")
    values = _commands.status_values(output)
    _refuse_mismatch(store, device_id, "test", values)
    message = _commands.error_marker(output)
    if message:
        _save(store, device_id, lambda target: _failed(target, message, "test", values))
        raise TrustedDeviceError(message, 502, "protocol")
    access = available(store)
    failed = [label for key, label in (("factory_host", "Factory Host SSH"), ("github", "GitHub")) if values.get(key) != "ok"]
    detail = "Factory Host and GitHub access answered." if not failed else f"Check failed: {', '.join(failed)}."
    row = _record(_state.read(store), device_id)
    try:
        connection = _tailscale_service.check_connection(store, row)
    except Exception:  # noqa: BLE001 - command access is the test's result; a path measurement must not hide it
        connection = None

    def update(target: DeviceRecord) -> None:
        installed = dict(target.access)
        target.access = _commands.access_from(values, access)
        for key in ("host", "user", "port"):
            if installed.get(key) is not None:
                target.access[key] = installed[key]
        target.device = _commands.device_with_openshell(target.device, values)
        target.connection = connection
        target.last_checked_at = now_iso()
        target.status = "error" if failed else "ready"
        target.error = None if not failed else detail
        target.last_action = {"action": "test", "status": "failed" if failed else "succeeded", "detail": detail, "at": now_iso()}

    return public_device(_save(store, device_id, update))


def refresh(store, device_id: str, *, client=None) -> dict:
    result = _agent_run(store, device_id, "refresh", _commands.agent_refresh_command(), client=client, timeout=180)
    output = str(result.get("output") or "")
    values = _commands.status_values(output)
    _refuse_mismatch(store, device_id, "refresh", values)
    message = _commands.error_marker(output)
    if _commands.REFRESHED not in output:
        detail = message or "The device did not confirm the refreshed access."
        _save(store, device_id, lambda target: _failed(target, detail, "refresh", values))
        raise TrustedDeviceError(detail, 502, "protocol")
    access = available(store)
    verified = values.get("factory_host") == "ok" and values.get("github") == "ok"
    detail = "Access refreshed from saved Connections." if verified else "Access was refreshed, but one or more checks failed."

    def update(target: DeviceRecord) -> None:
        target.access = _commands.access_from(values, access)
        target.device = _commands.device_with_openshell(target.device, values)
        target.last_checked_at = now_iso()
        target.status = "ready" if verified else "error"
        target.error = None if verified else detail
        target.last_action = {"action": "refresh", "status": "succeeded" if verified else "partial", "detail": detail, "at": now_iso()}

    return public_device(_save(store, device_id, update))


def remove(store, device_id: str, *, client=None) -> dict:
    with _lock(store, device_id):
        row = _record(_state.read(store), device_id)
        if row.access_state == "pending" and not row.client_token_hash:
            _state.modify(store, lambda state: _without(state, device_id))
            return {"removed": True, "detail": "The pending device was dismissed."}
        if row.access_state != "removing":
            row = _save(store, device_id, lambda target: _begin_removal(target))
        if not row.host_key_removed and (row.ssh_public_key or row.access.get("factory_host")):
            try:
                _host_access.remove_key(device_id)
            except Exception as exc:  # noqa: BLE001
                message = f"The Factory Host key could not be removed, so nothing was changed: {exc}"
                _save(store, device_id, lambda target: _removal_failed(target, message))
                raise TrustedDeviceError(message, 502, "protocol") from None
            row = _save(store, device_id, lambda target: _host_key_removed(target))
        if not row.device_cleaned:
            try:
                result = _transport.run(row, _commands.agent_remove_command(), client=client, timeout=120)
            except Exception as exc:  # noqa: BLE001
                code = getattr(exc, "code", "")
                message = f"Factory Host access was revoked, but the device was not reached. {exc}" if isinstance(exc, TrustedDeviceError) else {
                    "offline": "Factory Host access was revoked, but the device is offline. Bring it online, then retry removal.",
                    "unauthorized": "Factory Host access was revoked, but Factory's T3 access expired so the device's installed files "
                                    "could not be removed. Remove them on the device or reconnect it with a new Pairing URL.",
                }.get(code, "Factory Host access was revoked, but the device did not confirm removal.")
                _save(store, device_id, lambda target: _removal_failed(target, message, offline=code == "offline"))
                raise TrustedDeviceError(message, 503 if code == "offline" else 409, code) from None
            output = str(result.get("output") or "")
            if _commands.REMOVED not in output:
                message = _commands.error_marker(output) or "Factory Host access was revoked, but the device did not confirm removal."
                _save(store, device_id, lambda target: _removal_failed(target, message))
                raise TrustedDeviceError(message, 502, "protocol") from None
            row = _save(store, device_id, lambda target: _device_cleaned(target))
        _state.modify(store, lambda state: _without(state, device_id))
        return {"removed": True, "detail": "Factory Host access and the installed device configuration were removed."}


def _begin_removal(target: DeviceRecord) -> None:
    target.access_state = "removing"
    target.error = None
    target.last_action = {"action": "remove", "status": "running", "detail": "Revoking Factory Host access.", "at": now_iso()}


def _host_key_removed(target: DeviceRecord) -> None:
    target.host_key_removed = True
    target.last_action = {"action": "remove", "status": "running", "detail": "Host access revoked; removing device files.", "at": now_iso()}


def _device_cleaned(target: DeviceRecord) -> None:
    target.device_cleaned = True
    target.last_action = {"action": "remove", "status": "running", "detail": "Device files removed.", "at": now_iso()}


def _without(state: DeviceState, device_id: str) -> DeviceState:
    state.devices = [row for row in state.devices if row.id != device_id]
    return state


def device_install(store, device_id: str, token: str, certificate: str | None, ssh_public_key: str | None, *, client=None) -> str:
    """First use of an install token binds this device's encryption certificate and SSH key."""
    if not _DEVICE_ID.match(device_id or ""):
        raise TrustedDeviceError("The device identifier is invalid.", 422)
    certificate = _bundle.valid_certificate(certificate)
    if certificate is None:
        raise TrustedDeviceError("The device encryption certificate is invalid.", 422)
    try:
        from ..host_config import _validators as validators

        public_key = validators.ssh_public_key(str(ssh_public_key or ""))
    except Exception:
        raise TrustedDeviceError("The device SSH public key is invalid.", 422) from None
    with _lock(store, device_id, kind="delivery"):
        row = _record(_state.read(store), device_id)
        if row.access_state == "removing":
            raise TrustedDeviceError("This device is being removed. Retry removal in Factory Settings.", 409)
        if not _bundle.matches(token, row.install_token_hash):
            raise TrustedDeviceError("The install link is invalid or expired. Install access again from Factory Settings.", 401)
        if time.time() > row.install_token_expires_at:
            raise TrustedDeviceError("The install link expired. Install access again from Factory Settings.", 401)
        if row.install_certificate and row.install_certificate != certificate:
            raise TrustedDeviceError("This install link is already bound to another device key.", 409)
        if row.install_certificate and row.ssh_public_key != public_key:
            raise TrustedDeviceError("This install link is already bound to another device key.", 409)
        client_token = _bundle.new_token()
        origin = _bundle.public_origin()
        if not origin:
            raise TrustedDeviceError("The Factory needs a public HTTPS address before it can deliver device access.", 409)

        def bound(target: DeviceRecord) -> None:
            target.install_certificate = certificate
            target.ssh_public_key = public_key
            target.client_token_hash = _bundle.token_hash(client_token)
            target.access_state = "partial"
            target.status = "installing"
            target.error = None

        _save(store, device_id, bound)
    bundle = _bundle.bundle_text(row, client_token=client_token, origin=origin)
    ciphertext = _bundle.encrypt(certificate, bundle)
    try:
        _host_access.add_key(device_id, public_key)
    except Exception as exc:  # noqa: BLE001
        raise TrustedDeviceError(f"The device key could not be installed on the Factory Host: {exc}", 502) from None
    return ciphertext


def device_bundle(store, device_id: str, client_token: str) -> str:
    """Re-encrypt the current Connections to the certificate bound at install; the device token stays secret."""
    if not _DEVICE_ID.match(device_id or ""):
        raise TrustedDeviceError("The device identifier is invalid.", 422)
    with _lock(store, device_id, kind="delivery"):
        row = _record(_state.read(store), device_id)
        if row.access_state == "removing":
            raise TrustedDeviceError("This device is being removed. Retry removal in Factory Settings.", 409)
        if not _bundle.matches(client_token, row.client_token_hash):
            raise TrustedDeviceError("This device is no longer authorized. Add it again from Factory Settings.", 401)
        if not row.install_certificate:
            raise TrustedDeviceError("This device has no bound encryption key. Add it again.", 409)
        if not row.ssh_public_key:
            raise TrustedDeviceError("This device has no bound SSH key. Add it again.", 409)
        origin = _bundle.public_origin()
        if not origin:
            raise TrustedDeviceError("The Factory's public address is not configured.", 409)
        bundle = _bundle.bundle_text(row, client_token=client_token, origin=origin)
        ciphertext = _bundle.encrypt(row.install_certificate, bundle)
        try:
            _host_access.add_key(device_id, row.ssh_public_key)
        except Exception as exc:  # noqa: BLE001
            raise TrustedDeviceError(f"The device key could not be installed on the Factory Host: {exc}", 502) from None
        return ciphertext
