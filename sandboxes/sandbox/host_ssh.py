"""Factory Host SSH variable names and migration aliases.

The Factory Host's SSH settings are named ``FACTORY_HOST_SSH_*``. The older
``RESOURCE_PLANE_SSH_*`` names and the optional ``DEPLOYMENT_HOST_SSH_*`` overrides remain accepted while
existing environments and deployment snapshots migrate; new launches and snapshots always use the canonical names.
"""

from __future__ import annotations

from collections.abc import Mapping

HOST = "FACTORY_HOST_SSH_HOST"
USER = "FACTORY_HOST_SSH_USER"
PORT = "FACTORY_HOST_SSH_PORT"
KEY = "FACTORY_HOST_SSH_KEY"
PRIVATE_KEY = "FACTORY_HOST_SSH_PRIVATE_KEY"
PRIVATE_KEY_B64 = "FACTORY_HOST_SSH_PRIVATE_KEY_B64"

_CANONICAL = (HOST, USER, PORT, KEY, PRIVATE_KEY, PRIVATE_KEY_B64)
_ALIASES = {
    HOST: (HOST, "DEPLOYMENT_HOST_SSH_HOST", "RESOURCE_PLANE_SSH_HOST"),
    USER: (USER, "DEPLOYMENT_HOST_SSH_USER", "RESOURCE_PLANE_SSH_USER"),
    PORT: (PORT, "DEPLOYMENT_HOST_SSH_PORT", "RESOURCE_PLANE_SSH_PORT"),
    KEY: (KEY, "DEPLOYMENT_HOST_SSH_KEY", "RESOURCE_PLANE_SSH_KEY"),
    PRIVATE_KEY: (PRIVATE_KEY, "RESOURCE_PLANE_SSH_PRIVATE_KEY"),
    PRIVATE_KEY_B64: (PRIVATE_KEY_B64, "RESOURCE_PLANE_SSH_PRIVATE_KEY_B64"),
}

# Deployment snapshots carry the connection's fields and aliases; launch filtering also sees every alias.
DEPLOYMENT_NAMES = tuple(
    name for role in (HOST, USER, PORT, KEY, PRIVATE_KEY) for name in _ALIASES[role]
)
LAUNCH_NAMES = DEPLOYMENT_NAMES
ALL_NAMES = tuple(dict.fromkeys(name for role in _CANONICAL for name in _ALIASES[role]))


def names(role: str) -> tuple[str, ...]:
    """The canonical name followed by its accepted compatibility aliases."""
    return _ALIASES[role]


def read(values: Mapping[str, str] | None, role: str, default: str = "") -> str:
    """The first nonblank value for ``role``, preferring the canonical name."""
    if values:
        for name in _ALIASES[role]:
            raw = values.get(name)
            if isinstance(raw, str) and raw.strip():
                return raw
    return default


def read_sources(
    role: str,
    *,
    environ: Mapping[str, str] | None = None,
    dotenv: Mapping[str, str] | None = None,
    default: str = "",
) -> str:
    """Resolve one field from the process environment and then a dotenv mapping, canonical names first."""
    for name in _ALIASES[role]:
        for source in (environ, dotenv):
            if not source:
                continue
            raw = source.get(name)
            if isinstance(raw, str) and raw.strip():
                return raw
    return default


def setting(values: Mapping[str, str] | None, name: str, default: str = "") -> str:
    """Read any deployment setting, resolving Factory Host SSH fields through their aliases."""
    if name in _ALIASES:
        return read(values, name, default)
    if values:
        raw = values.get(name)
        if isinstance(raw, str):
            return raw
    return default


def canonicalize(values: Mapping[str, str]) -> dict[str, str]:
    """Replace legacy Factory Host SSH names with their canonical names; canonical values win."""
    result = {key: value for key, value in values.items() if key not in ALL_NAMES}
    for role in _CANONICAL:
        selected = read(values, role)
        if selected:
            result[role] = selected
    return result
