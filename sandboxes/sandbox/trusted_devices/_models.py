"""Trusted Device state and the public projection the Dashboard consumes."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field


def now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class TrustedDeviceError(RuntimeError):
    def __init__(self, message: str, status_code: int = 409, code: str | None = None) -> None:
        self.status_code = status_code
        self.code = code
        super().__init__(message)


class DeviceRecord(BaseModel):
    """One operator-approved device. The identity, session, and token hashes never leave the store."""

    id: str
    name: str
    environment_id: str
    origin: str
    platform: dict[str, Any] = Field(default_factory=dict)
    device: dict[str, Any] = Field(default_factory=dict)
    identity: dict[str, Any] = Field(default_factory=dict)
    session: dict[str, Any] | None = None
    tailscale: dict[str, Any] = Field(default_factory=dict)
    connection: dict[str, Any] | None = None
    install_token_hash: str | None = None
    install_token_expires_at: float = 0
    install_certificate: str | None = None
    ssh_public_key: str | None = None
    client_token_hash: str | None = None
    access_state: str = "pending"
    status: str = "pending"
    error: str | None = None
    access: dict[str, Any] = Field(default_factory=dict)
    device_cleaned: bool = False
    host_key_removed: bool = False
    last_checked_at: str | None = None
    last_action: dict[str, Any] | None = None
    created_at: str = Field(default_factory=now_iso)
    updated_at: str = Field(default_factory=now_iso)
    generation: int = 0


class DeviceState(BaseModel):
    devices: list[DeviceRecord] = Field(default_factory=list)
    revision: int = 0


_X86_64_ARCHES = {"x86_64", "x64", "amd64"}


def public_device(row: DeviceRecord) -> dict[str, Any]:
    """Everything the Dashboard may see; no pairing credential, session, certificate, or token hash."""
    tools = row.device.get("tools") if isinstance(row.device.get("tools"), dict) else {}
    arch = row.device.get("arch") or row.platform.get("arch")
    os_name = row.device.get("os") or row.platform.get("os")
    openshell_ready = bool(
        str(os_name or "").casefold() == "linux"
        and str(arch or "").casefold() in _X86_64_ARCHES
        and tools.get("dockerRunning")
        and tools.get("openshell")
        and tools.get("landlock", True)
        and tools.get("tailscaleSsh")
    )
    return {
        "id": row.id,
        "name": row.name,
        "environment_id": row.environment_id,
        "platform": {
            "os": row.platform.get("os") or row.device.get("os"),
            "arch": arch,
            "server_version": row.platform.get("server_version"),
            "hostname": row.device.get("hostname"),
        },
        "workstation": {
            "kind": "trusted-device",
            "openshell": {
                "ready": openshell_ready,
                "docker": bool(tools.get("docker")),
                "docker_running": bool(tools.get("dockerRunning")),
                "cli": bool(tools.get("openshell")),
                "landlock": bool(tools.get("landlock", True)),
                "tailscale_ssh": bool(tools.get("tailscaleSsh")),
                "reason": None if openshell_ready else _openshell_reason(row, arch, tools),
            },
        },
        "status": row.status,
        "access_state": row.access_state,
        "error": row.error,
        "tailscale": {
            "device_id": row.tailscale.get("device_id"),
            "name": row.tailscale.get("name"),
            "addresses": list(row.tailscale.get("addresses") or []),
        } if row.tailscale else None,
        "connection": row.connection,
        "access": {
            "factory_host": bool(row.access.get("factory_host")),
            "github": bool(row.access.get("github")),
            "organization": row.access.get("organization"),
            "host": row.access.get("host"),
            "user": row.access.get("user"),
            "port": row.access.get("port"),
        },
        "last_checked_at": row.last_checked_at,
        "last_action": row.last_action,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def _openshell_reason(row: DeviceRecord, arch: str | None, tools: dict) -> str:
    os_name = row.device.get("os") or row.platform.get("os")
    if str(os_name or "").casefold() != "linux":
        return "OpenShell requires a Linux Trusted Device."
    if str(arch or "").casefold() not in _X86_64_ARCHES:
        return "OpenShell requires a Linux x86_64 Trusted Device."
    if not tools.get("docker"):
        return "Install Docker on the Trusted Device."
    if not tools.get("dockerRunning"):
        return "Start Docker on the Trusted Device."
    if not tools.get("openshell"):
        return "Install the OpenShell CLI on the Trusted Device."
    if not tools.get("landlock", True):
        return "OpenShell requires a Linux kernel with Landlock enabled."
    if not tools.get("tailscaleSsh"):
        return "Enable Tailscale SSH on the Trusted Device (`sudo tailscale set --ssh`), then Test access."
    return "OpenShell is not ready on this Trusted Device."
