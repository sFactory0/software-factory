"""Resolve one OpenShell Launch Request into its image, repository, name, context, and provider environment."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from typing import Any
from uuid import uuid4

from shared.image import manifest_digest, playwright_reference

from sandbox._launcher_secrets import factory_repository_launch_env, provider_launch_env
from sandbox.config import resolve_factory_root
from sandbox.core import LaunchRequest
from sandbox.provenance import (
    LaunchRepository,
    factory_repository_identity,
    resolve_launch_repository,
)
from sandbox.sign_ins import Selection, validate_selections
from sandbox.trusted_devices._models import DeviceRecord
from sandbox.workstation import Resources, WorkstationContext

from ._errors import OpenShellError
from ._image import DEFAULT_LAYERS

# OpenShell rejects a sandbox name longer than 19 characters or outside the
# DNS-1123 label shape ("name exceeds maximum length (25 > 19)").
SANDBOX_NAME_LIMIT = 19
SANDBOX_NAME_SUFFIX = 6


def workstation_context(
    req: LaunchRequest,
    device: DeviceRecord,
    name: str,
    repository: str | None,
    *,
    repository_access: bool = False,
    provider_access: dict[str, str] | None = None,
    factory_host_access: bool = False,
    resources: Resources,
) -> WorkstationContext:
    capabilities = ["browser", "docker-isolation", "openshell", "t3"]
    if req.modal:
        capabilities.append("modal")
    if req.react_native:
        capabilities.append("react-native")
    access = {
        "github": "repository-read-write" if repository_access else "none",
        "factory_host": "available" if factory_host_access else "none",
    }
    if provider_access:
        access.update(provider_access)
    return WorkstationContext(
        kind="openshell-sandbox",
        backend="openshell",
        isolation="docker",
        parent_device=device.name,
        device_id=device.id,
        sandbox_id=name,
        hostname=device.device.get("hostname"),
        repository=repository,
        manifest_version=1,
        manifest_digest=manifest_digest(),
        playwright_image=playwright_reference(),
        capabilities=tuple(sorted(set(capabilities))),
        access=access,
        resources=resources,
    )


def layers(req: LaunchRequest) -> tuple[str, ...]:
    selected = list(DEFAULT_LAYERS)
    if req.modal:
        selected.append("modal_tooling")
    if req.react_native:
        selected.append("react_native")
    return tuple(dict.fromkeys(selected))


def sandbox_name(base: str) -> str:
    """A DNS-1123 label no longer than OpenShell's sandbox-name limit."""
    stem = re.sub(r"[^a-z0-9]+", "-", (base or "").strip().lower()).strip("-") or "sandbox"
    room = SANDBOX_NAME_LIMIT - SANDBOX_NAME_SUFFIX - 1
    stem = stem[:room].rstrip("-") or "sandbox"
    return f"{stem}-{uuid4().hex[:SANDBOX_NAME_SUFFIX]}"


def owner() -> str:
    from ._image import resolve_owner

    return resolve_owner()


def default_org() -> str:
    """The organization a bare repository name belongs to, as the Modal launcher resolves it."""
    from sandbox import host_config

    if host_config.on_factory_host():
        return host_config.github_org() or ""
    return os.environ.get("GH_ORG_NAME", "")


def repository(req: LaunchRequest) -> LaunchRepository | None:
    from sandbox import host_config

    try:
        return resolve_launch_repository(
            req.repo,
            default_org=default_org(),
            testing=req.testing,
            on_factory_host=host_config.on_factory_host(),
        )
    except ValueError as exc:
        raise OpenShellError(str(exc)) from None


def default_name(repository: LaunchRepository | None) -> str:
    """The name a sandbox takes from its repository; the testing baseline prefixes the app, not the repo."""
    if repository is None:
        return ""
    return f"test-{repository.name}" if repository.testing_baseline else repository.name


def sign_in_selections(req: LaunchRequest) -> dict[str, Selection]:
    """The selection each Provider was asked for (ADR 0214 amendment): automatic, a Sign-in id, or Selected Accounts.

    The optional ``sign_ins`` field maps Provider ids to a value ``validate_selections`` accepts; absent means automatic.
    """
    raw = getattr(req, "sign_ins", None)
    if raw is None:
        return {}
    if isinstance(raw, Mapping):
        raw = {provider: value.strip() if isinstance(value, str) else value for provider, value in raw.items()}
    try:
        return validate_selections(raw)
    except ValueError as exc:
        raise OpenShellError(str(exc)) from None


def factory_host_environment(repository: LaunchRepository | None) -> dict[str, str]:
    """The marker and Factory Host Connection a factory-repository launch receives (ADR 0220)."""
    return factory_repository_launch_env(
        resolve_factory_root() / ".env",
        target_repository_name=repository.full_name if repository is not None else None,
        factory_repository=factory_repository_identity(default_org()),
        host_config=True,
    )


def factory_access_host(access_env: dict[str, str]) -> str | None:
    """The HTTPS origin of the Factory capability endpoint, when the launch received one."""
    from urllib.parse import urlsplit

    url = access_env.get("FACTORY_GITHUB_TOKEN_URL", "")
    parsed = urlsplit(url)
    return f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else None


def factory_host_ssh_policy(factory_env: dict[str, str]) -> dict[str, Any]:
    """The ``policy_text`` SSH keyword arguments from a delivered Factory Host Connection, if valid."""
    from sandbox import host_ssh

    host = host_ssh.read(factory_env, host_ssh.HOST).strip()
    if not host:
        return {}
    try:
        port = int(host_ssh.read(factory_env, host_ssh.PORT, "22").strip() or "22")
    except ValueError:
        return {}
    return {"ssh_host": host, "ssh_port": port} if 1 <= port <= 65535 else {}


def provider_environment(
    repository: LaunchRepository | None,
    log,
) -> dict[str, str]:
    """Read the Host-held Provider credentials once, with the same sources Modal uses."""
    try:
        return provider_launch_env(
            resolve_factory_root() / ".env",
            target_repository_name=repository.full_name if repository is not None else None,
            factory_repository=factory_repository_identity(default_org()),
            host_antigravity=True,
            host_opencode=True,
            host_config=True,
            provider_only=True,
            log_cb=log,
        )
    except Exception as exc:  # noqa: BLE001 - a missing optional credential must not block the launch
        log(f"factory: Provider credentials could not be resolved; manual sign-in will be used ({exc})")
        return {}
