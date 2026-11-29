"""Builds filtered Modal Secret definitions for child sandboxes."""

from __future__ import annotations

import os
from pathlib import Path

import modal

_HOST_ONLY_EXCLUDED_KEYS: frozenset[str] = frozenset(
    {
        "CODEX_STATUS_SECRET",
        "FACTORY_BACKEND_LOCAL",
        "FACTORY_STATE_DB_PATH",
        "FACTORY_STATE_DIR",
        "FACTORY_MAINTENANCE_TRACKING",
        "SANDBOX_CONTROL_PLANE_URL",
        "DASHBOARD_CONTAINER_NAME",
        "DASHBOARD_COMPOSE_PROJECT",
    }
)

_SANDBOX_ENV_PASSTHROUGH_KEYS: tuple[str, ...] = (
    "GH_TOKEN",
    "GH_ORG_NAME",
    "CLOUDFLARE_TUNNEL_TOKEN",
    "SSH_AUTHORIZED_KEY",
    "OPENCODE_GO_API_KEY",
    "ANTIGRAVITY_CLIENT_ID",
    "ANTIGRAVITY_CLIENT_SECRET",
    "ANTIGRAVITY_TOKENS",
    "AGE_PRIVATE_KEY",
    "SOPS_AGE_KEY",
    "MODAL_TOKENS",
    "WEB_UI_USERNAME",
    "WEB_UI_PASSWORD",
    "RESOURCE_PLANE_DOMAIN",
    "RESOURCE_PLANE_ADMIN_TOKEN",
    "DB_HOST_DOMAIN",
    "DB_HOST_ADMIN_TOKEN",
    "APPS_BASE_DOMAIN",
    "DEFAULT_TIMEZONE",
    "MODAL_SANDBOX_ENDPOINT_URL",
    "CODEX_PROFILE_VOLUME_PREFIX",
)


def build_sandbox_secrets(dotenv_file: Path) -> list[modal.Secret]:
    """Resolves Modal Secrets injected into child sandboxes while excluding host-only backend vars."""
    if dotenv_file.is_file():
        from dotenv import dotenv_values

        filtered = {
            k: v
            for k, v in dotenv_values(dotenv_file).items()
            if k not in _HOST_ONLY_EXCLUDED_KEYS and v is not None
        }
        return [modal.Secret.from_dict(filtered)] if filtered else []

    env_dict = {
        k: os.environ[k]
        for k in _SANDBOX_ENV_PASSTHROUGH_KEYS
        if k in os.environ and os.environ[k]
    }
    return [modal.Secret.from_dict(env_dict)] if env_dict else []
