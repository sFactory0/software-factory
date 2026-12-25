"""Builds filtered Modal Secret definitions for child sandboxes."""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import modal

from sandbox import host_ssh, secrets_store
from sandbox.secrets_store import store_recipient
from sandbox.config import is_file_accessible

if TYPE_CHECKING:
    from sandbox.sign_ins import ProviderLeases

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class LaunchSecrets:
    """The filtered launch environment and the Modal Secret built from it."""

    env: dict[str, str]
    secrets: list[modal.Secret]


_FACTORY_HOST_ONLY_KEYS: tuple[str, ...] = (*host_ssh.LAUNCH_NAMES, "FACTORY_HOST_KNOWN_HOSTS")

# The age private key and its SOPS name are not here: a launch delivers them only to factory-repository sandboxes
# (ADR 0208 decision 1). Every sandbox gets AGE_RECIPIENT instead, derived from the same key.
_SANDBOX_ENV_PASSTHROUGH_KEYS: tuple[str, ...] = (
    "EXA_API_KEY",
    "CONTEXT7_API_KEY",
    "RESOURCE_PLANE_DOMAIN",
    "RESOURCE_PLANE_ADMIN_TOKEN",
    "APPS_BASE_DOMAIN",
    "DEFAULT_TIMEZONE",
    "DEFAULT_GIT_NAME",
    "DEFAULT_GIT_EMAIL",
    "MODAL_SANDBOX_TUNNEL_DOMAIN",
    "SSH_AUTHORIZED_KEY",
    "MODAL_SANDBOX_ENDPOINT_URL",
    "MODAL_PROFILE",
    "CODEX_PROFILE_VOLUME_PREFIX",
    "CLAUDE_PROFILE_VOLUME_PREFIX",
)

# Factory-repository sandboxes only (ADR 0208 decision 1): the age key under its SOPS name.
_FACTORY_REPOSITORY_ONLY_KEYS: tuple[str, ...] = ("SOPS_AGE_KEY",)

# Launch secrets a launch carries only when it asks for them (ADR 0208 decision 4). They pass the filter like any
# other name, and _withhold_unrequested removes them after every source has written, since the Host Configuration
# overlay can write either one from the store.
_REQUEST_GATED_KEYS: tuple[str, ...] = ("MODAL_TOKENS", "CLOUDFLARE_TUNNEL_TOKEN")

# The credentials a Provider needs inside a sandbox, independent of the Sandbox Backend.
_PROVIDER_LAUNCH_KEYS: frozenset[str] = frozenset(
    {
        "OPENCODE_GO_API_KEY",
        "FACTORY_OPENCODE_ACCOUNTS",
        "EXA_API_KEY",
        "CONTEXT7_API_KEY",
        "ANTIGRAVITY_TOKENS",
        "ANTIGRAVITY_CLIENT_ID",
        "ANTIGRAVITY_CLIENT_SECRET",
    }
)

# A repository's own environment file may carry application settings, but never a factory operator credential.
_OPERATOR_ONLY_ENV_KEYS: frozenset[str] = frozenset(
    {
        "WEB_UI_USERNAME",
        "WEB_UI_PASSWORD",
        "STAGING_WEB_UI_USERNAME",
        "STAGING_WEB_UI_PASSWORD",
        "GH_TOKEN",
        "GITHUB_TOKEN",
        "GH_ORG_NAME",
        "GH_ORG",
        "CLOUDFLARE_TUNNEL_TOKEN",
        "CLOUDFLARE_API_TOKEN",
        "CLOUDFLARE_ACCOUNT_ID",
        "AGE_PRIVATE_KEY",
        "SOPS_AGE_KEY",
        "AGE_RECIPIENT",
        "STAGING_AGE_PRIVATE_KEY",
        "MODAL_TOKENS",
        "RESOURCE_PLANE_ADMIN_TOKEN",
        *host_ssh.ALL_NAMES,
        "FACTORY_HOST_KNOWN_HOSTS",
        "FACTORY_API_TOKEN",
        "FACTORY_API_URL",
        "FACTORY_GITHUB_TOKEN_URL",
        "FACTORY_GITHUB_CAPABILITY",
        "FACTORY_CREDENTIAL_SOURCES",
        "CODEX_STATUS_SECRET",
        "CLAUDE_STATUS_SECRET",
    }
)


def filter_repository_env(values: dict[str, str]) -> dict[str, str]:
    """Keep a project's own settings while dropping every name the Factory owns."""
    return {key: value for key, value in values.items() if key not in _OPERATOR_ONLY_ENV_KEYS}


def _configuration_age_key(raw: dict[str, str], *, on_host: bool) -> str | None:
    """The configuration-store key: the saved one on a Factory Host, else the launching environment's (ADR 0130)."""
    if on_host:
        from sandbox.host_config import age_private_key

        return age_private_key()
    return (raw.get("AGE_PRIVATE_KEY") or raw.get("SOPS_AGE_KEY") or "").strip() or None


def _age_recipient(private_key: str | None) -> str | None:
    """The public recipient of the configuration-store key, from the registry's own derivation (ADR 0208 decision 2)."""
    if not private_key:
        return None
    from sandbox.host_config import REGISTRY

    try:
        return REGISTRY.get("age_private_key").public_value(private_key)
    except Exception:  # noqa: BLE001 - a malformed key omits the recipient; the launch itself still proceeds
        logger.warning("The configuration-store age key is malformed, so this launch sets no AGE_RECIPIENT.")
        return None


def _withhold_unrequested(
    filtered: dict[str, str],
    sources: dict[str, str],
    *,
    modal_requested: bool,
    tunnel_requested: bool,
) -> None:
    """Drop each request-gated launch secret this launch did not ask for, whichever source wrote it (ADR 0208 decision 4)."""
    for name, requested in (("MODAL_TOKENS", modal_requested), ("CLOUDFLARE_TUNNEL_TOKEN", tunnel_requested)):
        if not requested:
            filtered.pop(name, None)
            sources.pop(name, None)


def provider_env_from_leases(leases: ProviderLeases) -> dict[str, str]:
    """The launch environment of each shared Provider this launch leased (ADR 0204, ADR 0214).

    Each Provider's leases are primary first. ``ANTIGRAVITY_TOKENS`` lists every leased Antigravity account, one entry
    per lease with its instance id, the primary first. ``OPENCODE_GO_API_KEY`` carries the primary OpenCode key and
    ``FACTORY_OPENCODE_ACCOUNTS`` the key of each further OpenCode account. A Provider with no lease adds nothing.
    Exclusive Providers never reach the environment: their files are staged by the backend.
    """
    from sandbox.providers import sign_in_blob_names
    from sandbox.sign_ins import instance_ids

    env: dict[str, str] = {}
    (antigravity_blob,) = sign_in_blob_names("antigravity")
    (opencode_blob,) = sign_in_blob_names("opencode")
    antigravity = leases.leases.get("antigravity") or []
    if antigravity:
        ids = instance_ids("antigravity", [lease.account_name for lease in antigravity])
        entries = []
        for instance_id, lease in zip(ids, antigravity):
            saved = json.loads(lease.files[antigravity_blob])
            entries.append({
                "instance_id": instance_id,
                "name": lease.account_name,
                "token": saved["refresh_token"],
                "client_id": saved["client_id"],
                "client_secret": saved["client_secret"],
            })
        env["ANTIGRAVITY_TOKENS"] = json.dumps(entries)
    opencode = leases.leases.get("opencode") or []
    if opencode:
        ids = instance_ids("opencode", [lease.account_name for lease in opencode])
        env["OPENCODE_GO_API_KEY"] = opencode[0].files[opencode_blob].decode("utf-8")
        extra = [
            {"instance_id": instance_id, "display_name": lease.account_name, "key": lease.files[opencode_blob].decode("utf-8")}
            for instance_id, lease in zip(ids[1:], opencode[1:])
        ]
        if extra:
            env["FACTORY_OPENCODE_ACCOUNTS"] = json.dumps(extra)
    return env


def provider_launch_env(
    dotenv_file: Path,
    *,
    target_repository_name: str | None = None,
    factory_repository: str | None = None,
    launch_api_env: dict[str, str] | None = None,
    host_config: bool = False,
    leases: ProviderLeases | None = None,
    provider_only: bool = False,
    modal_requested: bool = False,
    tunnel_requested: bool = True,
) -> dict[str, str]:
    """Resolves the launch environment a development sandbox receives.

    Shared Sign-ins (Antigravity, OpenCode) enter the environment only from ``leases``, the Sign-ins this launch
    holds; a launch without leases carries none. Modal wraps this result in a Secret; OpenShell passes the
    provider-only subset as launch environment.
    """
    from sandbox.host_config import REGISTRY
    from sandbox.host_config._registry import launch_scope_allows
    from sandbox.provenance import factory_repository_identity, is_factory_repository

    if is_file_accessible(dotenv_file):
        from dotenv import dotenv_values

        raw = {k: v for k, v in dotenv_values(dotenv_file).items() if v is not None}
    else:
        raw = {k: os.environ[k] for k in os.environ if os.environ[k]}
    if factory_repository is None and host_config and os.environ.get("FACTORY_BACKEND_LOCAL") == "1":
        from sandbox import host_config as host_settings

        factory_repository = factory_repository_identity(host_settings.github_org())
    factory_repository = factory_repository or factory_repository_identity(
        raw.get("GH_ORG_NAME")
    )
    factory_launch = is_factory_repository(target_repository_name, factory_repository)
    allowed = set(_SANDBOX_ENV_PASSTHROUGH_KEYS)
    allowed.update(_REQUEST_GATED_KEYS)
    allowed.update(key.launch_env for key in REGISTRY.keys if key.launch_env)
    if factory_launch:
        # The bootstrap connection is the factory's own administration credential. Only the exact Factory
        # repository receives it; a saved Factory Host connection still overrides these values below.
        allowed.update(_FACTORY_HOST_ONLY_KEYS)
        allowed.update(_FACTORY_REPOSITORY_ONLY_KEYS)
    # Derived before the scope filter below removes the private key from project sandboxes (ADR 0208 decision 2).
    on_host = host_config and os.environ.get("FACTORY_BACKEND_LOCAL") == "1"
    recipient = store_recipient() if secrets_store.enabled() else _age_recipient(_configuration_age_key(raw, on_host=on_host))
    filtered = {k: v for k, v in raw.items() if k in allowed}
    for key in REGISTRY.keys:
        if key.launch_env and not launch_scope_allows(
            key, target_repository_name, factory_repository
        ):
            filtered.pop(key.launch_env, None)
    if not factory_launch:
        # A project or standalone sandbox never inherits host-administration credentials (ADR 0185).
        for variable in _FACTORY_HOST_ONLY_KEYS:
            filtered.pop(variable, None)
    if launch_api_env:
        filtered.update(launch_api_env)
    credential_sources: dict[str, str] = {}
    if on_host:
        from sandbox.host_config import apply_to_secrets

        # The store beats dotenv and process environment; an unset value removes a stale one.
        apply_to_secrets(
            filtered,
            target_repository_name,
            credential_sources,
            factory_repository,
            modal_requested=modal_requested,
        )
    _withhold_unrequested(
        filtered, credential_sources, modal_requested=modal_requested, tunnel_requested=tunnel_requested
    )
    if credential_sources:
        filtered["FACTORY_CREDENTIAL_SOURCES"] = json.dumps(credential_sources, sort_keys=True)
    if leases is not None:
        # The launch's own leases are the only Sign-in source: dotenv and process values are never Sign-ins here.
        filtered.update(provider_env_from_leases(leases))
    if filtered.get("ANTIGRAVITY_TOKENS"):
        # The sandbox's startup script reads the CLI's client from its own environment. It comes from the repository
        # constants, never from the operator's environment or .env (ADR 0130, decision 10).
        from shared.antigravity_client import ANTIGRAVITY_CLIENT_ID, ANTIGRAVITY_CLIENT_SECRET

        filtered["ANTIGRAVITY_CLIENT_ID"] = ANTIGRAVITY_CLIENT_ID
        filtered["ANTIGRAVITY_CLIENT_SECRET"] = ANTIGRAVITY_CLIENT_SECRET
    else:
        filtered.pop("ANTIGRAVITY_CLIENT_ID", None)
        filtered.pop("ANTIGRAVITY_CLIENT_SECRET", None)
    if provider_only:
        filtered = {key: value for key, value in filtered.items() if key in _PROVIDER_LAUNCH_KEYS and value}
    if recipient:
        # Every sandbox, OpenShell included, gets the recipient that push-repo-env encrypts to (ADR 0208 decision 2).
        filtered["AGE_RECIPIENT"] = recipient
    return filtered


def factory_repository_launch_env(
    dotenv_file: Path,
    *,
    target_repository_name: str | None = None,
    factory_repository: str | None = None,
    host_config: bool = False,
) -> dict[str, str]:
    """The repository marker and Factory Host Connection an exact factory-repository launch receives (ADR 0220).

    Only these launch variables travel here: the marker and the Factory Host SSH connection (host, user, port, key
    material and pinned hosts). Age keys, the Resource Plane admin token, the dashboard login, deployment tokens and
    the Docker session never enter this launch environment. A project, standalone or lookalike launch receives nothing.
    """
    from sandbox.host_config._registry import factory_repository_launch_signal
    from sandbox.provenance import factory_repository_identity, is_factory_repository

    if is_file_accessible(dotenv_file):
        from dotenv import dotenv_values

        raw = {k: v for k, v in dotenv_values(dotenv_file).items() if v is not None}
    else:
        raw = {k: os.environ[k] for k in os.environ if os.environ[k]}
    if factory_repository is None and host_config and os.environ.get("FACTORY_BACKEND_LOCAL") == "1":
        from sandbox import host_config as host_settings

        factory_repository = factory_repository_identity(host_settings.github_org())
    factory_repository = factory_repository or factory_repository_identity(
        raw.get("GH_ORG_NAME")
    )
    if not is_factory_repository(target_repository_name, factory_repository):
        return {}
    selected = {key: value for key, value in raw.items() if key in _FACTORY_HOST_ONLY_KEYS}
    if host_config and os.environ.get("FACTORY_BACKEND_LOCAL") == "1":
        from sandbox.host_config._factory_host import apply_launch_secrets

        apply_launch_secrets(selected, target_repository_name, factory_repository)
    selected.update(factory_repository_launch_signal(target_repository_name, factory_repository))
    return {key: value for key, value in selected.items() if value}


def build_sandbox_secrets(
    dotenv_file: Path,
    *,
    target_repository_name: str | None = None,
    factory_repository: str | None = None,
    launch_api_env: dict[str, str] | None = None,
    host_config: bool = False,
    leases: ProviderLeases | None = None,
    modal_requested: bool = False,
    tunnel_requested: bool = True,
) -> LaunchSecrets:
    """Resolves the launch environment and the Modal Secret injected into child sandboxes.

    ``modal_requested`` (``--modal``) and ``tunnel_requested`` (the Cloudflare tunnel is enabled) decide whether
    the Modal Profiles and the tunnel token are delivered at all (ADR 0208 decision 4). The filtered
    environment is returned as well, so the Workstation Context declares the same delivered access.
    """
    filtered = provider_launch_env(
        dotenv_file,
        target_repository_name=target_repository_name,
        factory_repository=factory_repository,
        launch_api_env=launch_api_env,
        host_config=host_config,
        leases=leases,
        modal_requested=modal_requested,
        tunnel_requested=tunnel_requested,
    )
    return LaunchSecrets(env=filtered, secrets=[modal.Secret.from_dict(filtered)] if filtered else [])
