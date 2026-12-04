"""The tunnel token, configuration-store keys, and Resource Plane access, resolved from the store when used (ADR 0130).

Like the GitHub access of ``_github``: on a Factory Host or Local Factory the store is authoritative and a stale
environment value (or a dead alias) never stands in for a removed one; local CLI runs keep reading the environment.
The Resource Plane domain stores only an override, so ``None`` means "derive resources.<APPS_BASE_DOMAIN>" and the
caller keeps its existing derivation.
"""

from collections.abc import Callable, MutableMapping

from ._launch import drop_stale_aliases, on_factory_host
from ._registry import REGISTRY
from ._service import HostConfig

# Launch variable -> registry key, for every Connection this module overlays (the keys declared ``connection=True``).
_VARIABLES = {key.launch_env: key.name for key in REGISTRY.keys if key.connection}


def age_private_key() -> str | None:
    return HostConfig().resolve("age_private_key") or None


def resource_plane_token(fallback: Callable[[], str | None]) -> str | None:
    """The saved Admin Token on a host, else what ``fallback`` finds in the environment."""
    return (HostConfig().resolve("resource_plane_admin_token") or None) if on_factory_host() else fallback()


def resource_plane_domain(fallback: Callable[[], str | None]) -> str | None:
    """The saved override on a host (``None`` to derive it), else what ``fallback`` finds in the environment."""
    return (HostConfig().resolve("resource_plane_domain") or None) if on_factory_host() else fallback()


def overlay_connections(env: MutableMapping[str, str]) -> MutableMapping[str, str]:
    """On a Factory Host, make ``env`` carry the stored values of these Connections and drop stale copies."""
    if not on_factory_host():
        return env
    config = HostConfig()
    for variable, key in _VARIABLES.items():
        value = config.resolve(key)
        if value:
            env[variable] = value
        else:
            env.pop(variable, None)
    return drop_stale_aliases(env)
