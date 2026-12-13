"""Launch paths on a Factory Host or Local Factory read the store; local CLI launches keep the environment."""

import json
import os
from collections.abc import Callable, MutableMapping

from ._modal_model import DEFAULT_ENVIRONMENT
from ._modal_profiles import ModalProfiles
from ._service import HostConfig


# Names the code also read for the Connections of ``_connections``; a host ignores them, so a removed value stays removed.
_STALE_ALIASES = ("CF_TOKEN", "SOPS_AGE_KEY", "DB_HOST_ADMIN_TOKEN", "RESOURCE_PLANE_TOKEN", "DB_HOST_TOKEN", "DB_HOST_DOMAIN", "RESOURCE_PLANE_URL", "DB_HOST_URL")


def drop_stale_aliases(env: MutableMapping[str, str]) -> MutableMapping[str, str]:
    for alias in _STALE_ALIASES:
        env.pop(alias, None)
    return env


def on_factory_host() -> bool:
    return os.environ.get("FACTORY_BACKEND_LOCAL") == "1"


def ssh_public_key(fallback: Callable[[], str]) -> str:
    """The stored key, else the tracked ``shared/ssh-key.pub`` (the registry default), on a host."""
    if on_factory_host():
        return HostConfig().resolve("ssh_public_key") or fallback()
    return fallback()


def git_identity(fallback: Callable[[], dict[str, str]]) -> dict[str, str]:
    if not on_factory_host():
        return fallback()
    config = HostConfig()
    identity: dict[str, str] = {}
    if name := config.resolve("git_name"):
        identity.update(GIT_AUTHOR_NAME=name, GIT_COMMITTER_NAME=name, DEFAULT_GIT_NAME=name)
    if email := config.resolve("git_email"):
        identity.update(GIT_AUTHOR_EMAIL=email, GIT_COMMITTER_EMAIL=email, DEFAULT_GIT_EMAIL=email)
    return identity


def timezone(fallback: Callable[[], str]) -> str:
    """A host has no maintainer default: with nothing saved the sandbox runs in UTC."""
    if not on_factory_host():
        return fallback()
    return HostConfig().resolve("timezone") or "UTC"


def tunnel_domain(fallback: Callable[[], str]) -> str:
    if not on_factory_host():
        return fallback()
    return HostConfig().resolve("tunnel_domain") or ""


def modal_tokens() -> str | None:
    """The stored Modal Profiles as the MODAL_TOKENS JSON a sandbox reads, or ``None`` when there are none."""
    entries = ModalProfiles().entries()
    if not entries:
        return None
    return json.dumps([
        {"name": entry.name, "token_id": entry.token_id, "token_secret": entry.token_secret,
         "environment": entry.environment or DEFAULT_ENVIRONMENT, **({"active": True} if entry.default else {})}
        for entry in entries
    ])


def apply_to_secrets(
    filtered: dict[str, str],
    target_repository: str | None = None,
    sources: dict[str, str] | None = None,
    factory_repository: str | None = None,
    *,
    modal_requested: bool = False,
) -> None:
    """Override the environment-derived launch secrets with the store, even when a value is unset.

    ``sources`` records which launch variables came from Factory-managed settings so a
    sandbox can explain where a copy of a credential came from (ADR 0190). Values are
    never included: only the variable name and the owning surface. ``MODAL_TOKENS`` comes
    from the stored Modal Profiles only for a launch that requests ``--modal`` (ADR 0208 decision 4).
    """
    if tokens := (modal_tokens() if modal_requested else None):
        filtered["MODAL_TOKENS"] = tokens
        if sources is not None:
            sources["MODAL_TOKENS"] = "dashboard"
    else:
        filtered.pop("MODAL_TOKENS", None)
        if sources is not None:
            sources.pop("MODAL_TOKENS", None)
    for variable, value in HostConfig().launch_env(
        target_repository, factory_repository
    ).items():
        if value:
            filtered[variable] = value
            if sources is not None:
                sources[variable] = "dashboard"
        else:
            filtered.pop(variable, None)
            if sources is not None:
                sources.pop(variable, None)
    # A host that has a Resource Plane token reaches the Resource Plane at its derived domain unless one is saved.
    if filtered.get("RESOURCE_PLANE_ADMIN_TOKEN") and not filtered.get("RESOURCE_PLANE_DOMAIN"):
        derived = HostConfig().registry.get("resource_plane_domain").derived
        if derived and (domain := derived()):
            filtered["RESOURCE_PLANE_DOMAIN"] = domain
    from ._factory_host import apply_launch_secrets

    apply_launch_secrets(filtered, target_repository, factory_repository)
    drop_stale_aliases(filtered)
