"""Render the Factory Backend host-service systemd unit for a role (ADR 0248)."""

from __future__ import annotations

from pathlib import Path

from sandbox.backend_addresses import (
    host_service_role,
    validate_host_service_bind_address,
)

from ._paths import HostServiceLayout, ROLE_LABELS
from ._tools import tools_path

TEMPLATE_PATH = Path(__file__).resolve().parent / "deploy" / "factory-backend.service.template"
REQUIRED_DIRECTIVES = (
    "After=network-online.target docker.service",
    "EnvironmentFile=",
    'Environment="PATH=',
    "ExecStart=",
    "Restart=on-failure",
    "UMask=0077",
    "NoNewPrivileges=true",
    "ProtectSystem=full",
)


def render_unit(
    role: str,
    *,
    layout: HostServiceLayout,
    bind_address: str | None = None,
    port: int | None = None,
    template_path: Path | None = None,
) -> str:
    """Render one live or Preview unit with its explicit bridge address and role port."""
    clean_role = host_service_role(role)
    template_file = Path(template_path or TEMPLATE_PATH)
    if not template_file.is_file():
        raise FileNotFoundError(f"Host-service unit template is missing: {template_file}")
    if bind_address is None:
        from sandbox.backend_addresses import host_service_bind_address

        bind_address = host_service_bind_address()
    address = validate_host_service_bind_address(bind_address)
    if port is None:
        from sandbox.backend_addresses import host_service_port

        port = host_service_port(clean_role)
    if isinstance(port, str) and str(port).isdigit():
        port = int(port)
    if not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError(f"Host-service port must be between 1 and 65535; got {port!r}.")
    service_dir = layout.role_dir(clean_role)
    rendered = template_file.read_text(encoding="utf-8")
    for placeholder, value in (
        ("{{role_label}}", ROLE_LABELS[clean_role]),
        ("{{service_dir}}", service_dir),
        ("{{bind_address}}", address),
        ("{{port}}", str(port)),
        ("{{tools_path}}", tools_path(f"{service_dir}/current")),
    ):
        rendered = rendered.replace(placeholder, value)
    if "{{" in rendered or "}}" in rendered:
        raise ValueError("The host-service unit template has an unresolved placeholder.")
    for directive in REQUIRED_DIRECTIVES:
        if directive not in rendered:
            raise ValueError(f"The host-service unit is missing required directive {directive!r}.")
    if "/var/run/docker.sock" in rendered or "docker.sock" in rendered:
        raise ValueError("The host-service unit must not mount the Docker socket.")
    return rendered


__all__ = ["TEMPLATE_PATH", "render_unit"]
