"""Core sandbox lifecycle management, provisioning pipeline, and data schemas."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from sandbox.config import (
    DEFAULT_METRO_PORT,
    DEFAULT_SNAPSHOT_TIMEOUT,
    DEFAULT_T3_PORT,
    DEFAULT_WEB_PORT,
    DEFAULT_XFCE_PORT,
)
from sandbox.docker_cloud_sizes import DOCKER_CLOUD_SIZES
from sandbox.launch_options import MEMORY_ERROR, active_options, launch_values, option_error


class LaunchRequest(BaseModel):
    # Per Provider (ADR 0214): "automatic" or absent (one automatic lease), a Sign-in id (one named lease), or a
    # non-empty list of account ids (one lease per account, primary first; any failure stops the launch).
    sign_ins: dict[str, str | list[str]] | None = None
    repo: str | None = None
    testing: bool = False
    github_branch: str = "main"
    full_clone: bool = False
    name: str | None = None
    from_snapshot: str | None = None
    snapshot_has_t3: bool | None = None
    backend: str = "modal"
    backend_device: str | None = None
    vm: bool = False
    memory: int | None = None
    docker_size: str | None = None
    no_cloudflare: bool = False
    react_native: bool = False
    metro_port: int = DEFAULT_METRO_PORT
    admin: bool = False
    modal: bool = False
    profile: str | None = None
    sops: bool = False
    xfce: bool = False
    xfce_port: int = DEFAULT_XFCE_PORT
    xfce_password: str | None = None


class LaunchResponse(BaseModel):
    sandbox_id: str
    app_name: str
    sandbox_name: str
    backend: str = "modal"
    software_factory_commit: str | None = None
    device_id: str | None = None
    device_name: str | None = None
    ssh_info: tuple[str, int] | None = None
    ssh_command: str | None = None
    ssh_config: str | None = None
    metro_url: str | None = None
    metro_port: int | None = None
    t3_url: str | None = None
    t3_port: int | None = None
    t3_pair_url: str | None = None
    device_port: int | None = None
    t3_qr_code: str | None = None
    codex_profile: str | None = None
    claude_profile: str | None = None
    providers: dict[str, str] = {}
    # One row per Provider lease, primary account first, in launch order: {provider, sign_in_id, name, reason,
    # account_id, account_name, primary, instance_id} (ADR 0214, LaunchCopies.report()).
    sign_ins: list[dict[str, Any]] = []
    t3_persist: bool = False
    t3_connect: dict[str, Any] | None = None
    expires_at: str | None = None
    xfce_url: str | None = None
    xfce_port: int | None = None
    xfce_password: str | None = None
    memory_gb: int | None = None
    cloudflare_enabled: bool = True
    sops_enabled: bool = False
    is_vm: bool = False
    launch_config_recorded: bool = True
    launch_config_warning: str | None = None


class SnapshotRequest(BaseModel):
    sandbox_id: str
    ttl_days: int = 30
    terminate: bool = False
    name: str = ""
    timeout: int = DEFAULT_SNAPSHOT_TIMEOUT


class SnapshotResponse(BaseModel):
    sandbox_id: str
    image_id: str
    ttl_days: int
    ttl_seconds: int
    terminated: bool
    rootfs_bytes: int | None = None


def validate_launch_request(req: LaunchRequest) -> None:
    """Validates configuration parameters and port assignments.

    Raises ValueError for invalid VM memory, incompatible T3 options, or
    enabled service ports that conflict with each other or the reserved web port.
    Memory, when supplied, must be at least 1 GB and requires a VM.
    """
    values = launch_values(req)
    if "vm" in active_options(values):  # --xfce implies --vm
        req.vm = True
        values["vm"] = True
    if req.backend not in {"modal", "openshell", "docker"}:
        raise ValueError("--backend must be 'modal', 'openshell' or 'docker'.")
    if req.backend == "openshell":
        if not (req.backend_device or "").strip():
            raise ValueError("--backend openshell requires --backend-device naming a qualified Trusted Device.")
    elif req.backend_device:
        raise ValueError("--backend-device can only be used with --backend openshell.")
    if req.backend in {"openshell", "docker"}:
        unsupported = [
            flag for flag, enabled in (
                ("--from-snapshot", bool(req.from_snapshot)), ("--vm", bool(req.vm)),
                ("--xfce", bool(req.xfce)), ("--memory", req.memory is not None),
                ("--react-native", bool(req.react_native)), ("--sops", bool(req.sops)),
                ("--profile", bool(req.profile)),
            ) if enabled
        ]
        if unsupported:
            scope = "the initial OpenShell scope" if req.backend == "openshell" else "the initial Docker scope"
            raise ValueError(
                f"--backend {req.backend} does not support {', '.join(unsupported)}. "
                f"These features remain Modal-only in {scope}."
            )
    if req.docker_size is not None:
        if req.backend != "docker":
            raise ValueError("--docker-size can only be used with --backend docker.")
        if req.docker_size not in {name for name, _, _ in DOCKER_CLOUD_SIZES}:
            names = ", ".join(name for name, _, _ in DOCKER_CLOUD_SIZES)
            raise ValueError(f"--docker-size must be one of: {names}.")
    if req.memory is not None and req.memory < 1:
        raise ValueError(MEMORY_ERROR)
    message = option_error(values)
    if message:
        raise ValueError(message)

    ports: list[tuple[str, int]] = []
    if req.react_native:
        ports.append(("--metro-port", req.metro_port))
    ports.append(("T3 Code", DEFAULT_T3_PORT))
    if req.xfce and req.xfce_port != DEFAULT_WEB_PORT:
        ports.append(("--xfce-port", req.xfce_port))

    used_ports: dict[int, str] = {}
    for flag, port in ports:
        if port == DEFAULT_WEB_PORT:
            raise ValueError(f"{flag} cannot be {DEFAULT_WEB_PORT}: reserved for Cloudflare Tunnel.")
        if port in used_ports:
            raise ValueError(f"{used_ports[port]} and {flag} must differ: port exposed multiple times.")
        used_ports[port] = flag
