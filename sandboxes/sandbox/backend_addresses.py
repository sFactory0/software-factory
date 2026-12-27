"""Where the Factory Backends are reached (issue #880, S1).

Each default is the Docker DNS name the Factory Host uses today, declared once here. Configuration overrides it, so a
host service (S2) can be reached by the same callers without a code change. With no configuration every function
returns its default, unchanged.
"""

from __future__ import annotations

from collections.abc import Mapping
import ipaddress
import os

DEFAULT_FACTORY_BACKEND_CONTAINER = "factory-backend"
DEFAULT_STAGING_BACKEND_CONTAINER = "factory-staging-backend"
DEFAULT_FACTORY_BACKEND_UPSTREAM = "factory-backend:8000"
DEFAULT_STAGING_BACKEND_UPSTREAM = "factory-staging-backend:8000"

# Host service (ADR 0248): Caddy runs in a container on dbhost-network, so the Factory Backend host
# service binds the Docker bridge address, never loopback or every interface. Each role gets its own
# port so the Production and Preview stacks can coexist on one Factory Host.
HOST_SERVICE_ROLES: tuple[str, ...] = ("live", "staging")
DEFAULT_HOST_SERVICE_BIND_ADDRESS = "172.24.0.1"
DEFAULT_HOST_SERVICE_PORTS: dict[str, int] = {"live": 8780, "staging": 8781}
HOST_SERVICE_BIND_ADDRESS_VAR = "FACTORY_HOST_SERVICE_BIND_ADDRESS"
HOST_SERVICE_PORT_VARS: dict[str, str] = {
    "live": "FACTORY_HOST_SERVICE_LIVE_PORT",
    "staging": "FACTORY_HOST_SERVICE_STAGING_PORT",
}

# Configuration names. SANDBOX_DASHBOARD_UPSTREAM predates this module.
FACTORY_BACKEND_UPSTREAM_VAR = "SANDBOX_DASHBOARD_UPSTREAM"
STAGING_BACKEND_UPSTREAM_VAR = "FACTORY_STAGING_BACKEND_UPSTREAM"


def _configured(name: str, default: str, values: Mapping[str, str] | None) -> str:
    """The process environment wins over the given values (such as Bootstrap Configuration).

    A blank value counts as unset at each layer, so a blank environment variable defers to the values and a blank
    everywhere yields the default.
    """
    for source in (os.environ.get(name), (values or {}).get(name)):
        raw = (source or "").strip().rstrip("/")
        if raw:
            return raw
    return default


def _origin(upstream: str) -> str:
    """Matches normalize_dashboard_upstream: a bare host:port is HTTP, any other bare host is HTTPS."""
    if "://" in upstream:
        return upstream.rstrip("/")
    return ("http://" if ":" in upstream else "https://") + upstream


def factory_backend_upstream(values: Mapping[str, str] | None = None) -> str:
    """The production Factory Backend as the Caddy routes reach it: host:port or an origin."""
    return _configured(FACTORY_BACKEND_UPSTREAM_VAR, DEFAULT_FACTORY_BACKEND_UPSTREAM, values)


def factory_backend_origin(values: Mapping[str, str] | None = None) -> str:
    """The same production Factory Backend as the origin the Dashboard BFF calls."""
    return _origin(factory_backend_upstream(values))


def staging_backend_upstream(values: Mapping[str, str] | None = None) -> str:
    """The Preview (staging) Factory Backend as the Caddy routes reach it: host:port or an origin."""
    return _configured(STAGING_BACKEND_UPSTREAM_VAR, DEFAULT_STAGING_BACKEND_UPSTREAM, values)


def staging_backend_origin(values: Mapping[str, str] | None = None) -> str:
    """The same Preview Factory Backend as the origin its Dashboard BFF and Caddy route use."""
    return _origin(staging_backend_upstream(values))


def host_service_role(role: str) -> str:
    """Normalizes the two Factory Backend host-service roles; Preview uses the declared ``staging`` role."""
    clean = (role or "").strip().lower()
    if clean in HOST_SERVICE_ROLES:
        return clean
    raise ValueError(f"Host service role must be one of {', '.join(HOST_SERVICE_ROLES)}; got {role!r}.")


def validate_host_service_bind_address(raw: str) -> str:
    """Validate a host-service bind address: never loopback or every interface."""
    clean = (raw or "").strip()
    try:
        address = ipaddress.ip_address(clean)
    except ValueError:
        raise ValueError(
            f"{HOST_SERVICE_BIND_ADDRESS_VAR} must be a non-loopback, non-unspecified IP address such as "
            f"{DEFAULT_HOST_SERVICE_BIND_ADDRESS}; got {raw!r}."
        ) from None
    if address.is_unspecified or address.is_loopback:
        raise ValueError(
            f"{HOST_SERVICE_BIND_ADDRESS_VAR} must be a non-loopback, non-unspecified IP address such as "
            f"{DEFAULT_HOST_SERVICE_BIND_ADDRESS}; got {raw!r}."
        )
    return str(address)


def host_service_bind_address(values: Mapping[str, str] | None = None) -> str:
    """The bridge IP the host service binds: never loopback or every interface because Caddy is a container."""
    return validate_host_service_bind_address(
        _configured(HOST_SERVICE_BIND_ADDRESS_VAR, DEFAULT_HOST_SERVICE_BIND_ADDRESS, values)
    )


def _host_service_port(role: str, values: Mapping[str, str] | None) -> int:
    name = HOST_SERVICE_PORT_VARS[role]
    raw = _configured(name, str(DEFAULT_HOST_SERVICE_PORTS[role]), values)
    if not raw.isdigit() or not 1 <= int(raw) <= 65535:
        raise ValueError(f"{name} must be a TCP port between 1 and 65535; got {raw!r}.")
    return int(raw)


def host_service_ports(values: Mapping[str, str] | None = None) -> dict[str, int]:
    """Both configured role ports; they must differ so live and Preview host services coexist."""
    ports = {role: _host_service_port(role, values) for role in HOST_SERVICE_ROLES}
    if ports["live"] == ports["staging"]:
        raise ValueError(
            f"{HOST_SERVICE_PORT_VARS['live']} and {HOST_SERVICE_PORT_VARS['staging']} must be different ports."
        )
    return ports


def host_service_port(role: str, values: Mapping[str, str] | None = None) -> int:
    return host_service_ports(values)[host_service_role(role)]


def host_service_bind(role: str, values: Mapping[str, str] | None = None) -> str:
    """The host service's bridge ``address:port`` as Caddy reaches it."""
    clean_role = host_service_role(role)
    return f"{host_service_bind_address(values)}:{host_service_port(clean_role, values)}"


def host_service_origin(role: str, values: Mapping[str, str] | None = None) -> str:
    return f"http://{host_service_bind(role, values)}"
